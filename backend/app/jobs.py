"""Trabalho aprovado no chat, executado de forma persistente fora do processo da API."""

import logging
import time
from functools import partial
from uuid import UUID

from psycopg import Error
from psycopg.types.json import Jsonb

from . import agent, browser, credits, usage
from .actions import post
from .auth import demo_mode
from .db import Connection, connect
from .integrations import IntegrationOwner, load_integration, workspace_provider
from .providers import BotProfile, ChatContext, ProviderError, Reply

logger = logging.getLogger(__name__)


def propose(
    conn: Connection, conversation_id: UUID, bot_id: UUID, target: str, task: str, sender: str
) -> int:
    payload = {
        "action": "delegate",
        "bot_id": str(bot_id),
        "bot_name": target,
        "task": task,
        "status": "review",
    }
    card_id = post(conn, conversation_id, f"Delegar para {target}", sender, "approval", payload)
    conn.execute(
        """INSERT INTO approvals (conversation_id, message_id, action, payload)
           VALUES (%s, %s, 'delegate', %s)""",
        (conversation_id, card_id, Jsonb(payload)),
    )
    return card_id


def enqueue(
    conn: Connection, conversation_id: UUID, card_id: int, bot_id: UUID, bot_name: str,
    kind: str, goal: str, start_url: str | None = None,
) -> None:
    conn.execute(
        """INSERT INTO agent_jobs (conversation_id, card_id, bot_id, bot_name, kind, goal, start_url)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (conversation_id, card_id, bot_id, bot_name, kind, goal, start_url),
    )


def update_card(conn: Connection, card_id: int, status: str, **payload: str | None) -> None:
    conn.execute(
        """WITH updated AS (
               UPDATE messages SET payload = payload || %s
               WHERE id = %s RETURNING conversation_id, kind
           )
           SELECT pg_notify('dot_events', json_build_object(
               'type', 'message', 'user_id', c.user_id, 'bot_id', c.bot_id, 'kind', updated.kind
           )::text) FROM updated JOIN conversations c ON c.id = updated.conversation_id""",
        (Jsonb({"status": status, **payload}), card_id),
    )


def conclude(conn: Connection, job: dict, status: str, result: str) -> None:
    with conn.transaction():
        update_card(conn, job["card_id"], status, step=None)
        if conn.execute(
            """UPDATE agent_jobs SET state = 'finished'
               WHERE id = %s AND state <> 'finished' RETURNING id""",
            (job["id"],),
        ).fetchone():
            post(conn, job["conversation_id"], result, job["bot_name"])


def execute(conn: Connection, job: dict) -> None:
    if job["bot_id"] is None:
        conclude(conn, job, "error", "O bot responsável pela tarefa foi excluído.")
        return
    if job["state"] == "running" and job["kind"] == "browse":
        browser.agent_finish(job["bot_id"])
        conclude(
            conn, job, "error",
            "A navegação foi interrompida por um reinício. Abra o navegador para conferir onde parou."
            " Para continuar, inicie uma nova tarefa.",
        )
        return

    owner = IntegrationOwner(job["company_id"], job["user_id"])
    with conn.transaction():
        profile = conn.execute(
            """SELECT name, instructions, focus, tone, model_tier FROM bots
               WHERE id = %s AND company_id = %s AND user_id = %s""",
            (job["bot_id"], owner.company_id, owner.user_id),
        ).fetchone()
        if profile is None:
            conclude(conn, job, "error", "O bot responsável pela tarefa foi excluído.")
            return
        integration = load_integration(conn, owner)
        conn.execute("UPDATE agent_jobs SET state = 'running' WHERE id = %s", (job["id"],))
        update_card(conn, job["card_id"], "running")
    bot = BotProfile(**profile)
    build, byok = workspace_provider(owner, integration, job["allow_external_ai"])
    if job["kind"] == "browse":
        agent.Run(agent.AgentJob(
            company_id=owner.company_id, user_id=owner.user_id,
            conversation_id=job["conversation_id"], conversation_bot_id=job["conversation_bot_id"],
            bot_id=job["bot_id"], profile=bot, goal=job["goal"], start_url=job["start_url"],
            card_id=job["card_id"], byok=byok, tier=credits.agent_tier(bot.model_tier),
            provider_factory=partial(build, credits.agent_tier(bot.model_tier)),
        ), conn).run(job["id"])
        return

    meter = credits.Meter(conn, owner.company_id, owner.user_id, byok)
    try:
        with conn.transaction(), usage.recording() as calls:
            with meter.reserve(bot.model_tier) as plan:
                decision = build(plan.tier).decide(ChatContext(
                    history=[], recent_checks=[], message=job["goal"], bot=bot, delegated=True,
                ))
                if not isinstance(decision, Reply):
                    raise ProviderError("O bot não entregou uma resposta textual para a tarefa.")
                meter.charge(plan, credits.credits_for(plan.tier, calls), job["bot_id"], "reply")
            usage.save(conn, owner.company_id, owner.user_id, job["conversation_bot_id"], calls)
            conclude(conn, job, "done", decision.text)
    except (credits.LimitReached, ProviderError) as exc:
        conclude(conn, job, "error", str(exc))


def process_one(conn: Connection) -> bool:
    with conn.transaction():
        candidates = conn.execute(
            """SELECT j.id FROM agent_jobs j JOIN conversations c ON c.id = j.conversation_id
               JOIN users u ON u.company_id = c.company_id AND u.id = c.user_id
               JOIN companies company ON company.id = c.company_id
               WHERE j.state <> 'finished' AND (NOT company.is_demo OR %s)
               ORDER BY j.id LIMIT 50""",
            (demo_mode(),),
        ).fetchall()
    for candidate in candidates:
        # Namespace negativo e separado dos locks de franquia/migração.
        lock = -candidate["id"]
        with conn.transaction():
            acquired = conn.execute(
                "SELECT pg_try_advisory_lock(%s) AS acquired", (lock,)
            ).fetchone()["acquired"]
        if not acquired:
            continue
        try:
            with conn.transaction():
                job = conn.execute(
                    """SELECT j.*, c.company_id, c.user_id, c.bot_id AS conversation_bot_id,
                              company.allow_external_ai, u.disabled_at, company.suspended_at
                       FROM agent_jobs j JOIN conversations c ON c.id = j.conversation_id
                       JOIN users u ON u.company_id = c.company_id AND u.id = c.user_id
                       JOIN companies company ON company.id = c.company_id
                       WHERE j.id = %s AND j.state <> 'finished'""",
                    (candidate["id"],),
                ).fetchone()
            if job is None:
                continue
            if job["disabled_at"] is not None:
                conclude(conn, job, "error", "A conta responsável pela tarefa está suspensa.")
            elif job["suspended_at"] is not None:
                conclude(conn, job, "error", "O acesso desta empresa está suspenso.")
            else:
                execute(conn, job)
            return True
        finally:
            with conn.transaction():
                conn.execute("SELECT pg_advisory_unlock(%s)", (lock,))
    return False


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    while True:
        try:
            with connect() as conn:
                while True:
                    if not process_one(conn):
                        time.sleep(1)
        except Error:
            logger.exception("Falha no worker de agentes. Nova tentativa em 2 segundos.")
            time.sleep(2)


if __name__ == "__main__":
    main()
