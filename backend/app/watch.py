"""Vigias: o bot fica de olho em uma fonte o tempo todo e chama a pessoa quando algo é urgente.

Fluxo:
1. No chat, a pessoa pede "fica de olho em X e me chama se Y". O bot propõe um vigia (card) e
   ele só passa a rodar depois que a pessoa confirma.
2. O worker lê a fonte de cada vigia no intervalo combinado e guarda cada coisa nova como evento.
   A fonte inbox recebe eventos de fora, pelo endpoint /api/hooks/watches/{id}/events.
3. Cada evento passa por uma triagem curta no nível Rápido. Se for urgente, o bot escreve, no
   nível dele, o que aconteceu, por que importa e um rascunho de resposta, posta um alerta no
   chat e manda um push de alerta. O resto entra no resumo do fim do dia.
4. O bot nunca responde nem envia nada sozinho: a pessoa confere o rascunho e envia ela mesma.

Para ligar uma nova integração (e-mail nativo, WhatsApp), basta uma função em SOURCES que
devolva os itens novos da fonte, ou entregar os eventos pelo endpoint de entrada.
"""

import hashlib
import hmac
import json
import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any
from uuid import UUID


from . import credits, memory, usage
from .actions import campaign_failures, post
from .db import Connection
from .integrations import IntegrationOwner, active_integration, workspace_provider
from .providers import (
    HANNI_NAME,
    BotProfile,
    LLMProvider,
    ProviderError,
    TriageContext,
    WatchEvent,
    WatchRequest,
)

logger = logging.getLogger(__name__)

SOURCE_LABELS: dict[str, str] = {
    "leads": "Leads fora do CRM",
    "campaign": "Disparos que falharam",
    "inbox": "Endereço de entrada",
}
# Integrações que ainda não existem: o bot explica em vez de prometer.
FUTURE_SOURCES: dict[str, str] = {
    "email": "o seu e-mail",
    "whatsapp": "o seu WhatsApp",
    "instagram": "o seu Instagram",
    "agenda": "a sua agenda",
    "outro": "essa fonte",
}
# Na primeira leitura, só as coisas mais recentes passam pela triagem; o resto vira histórico.
FIRST_RUN_TRIAGE = 10
# Hora local em que sai o resumo do dia com o que não era urgente.
DIGEST_HOUR = 18
# Limite de eventos por hora no endpoint de entrada de um vigia.
HOOK_PER_HOUR = 120
MAX_ATTEMPTS = 3


class WatchError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


@dataclass(frozen=True)
class Item:
    external_id: str
    sender: str = ""
    subject: str = ""
    body: str = ""


def every(minutes: int) -> str:
    if minutes % 1440 == 0:
        return "todo dia"
    if minutes % 60 == 0:
        hours = minutes // 60
        return "a cada hora" if hours == 1 else f"a cada {hours} horas"
    return "a cada minuto" if minutes == 1 else f"a cada {minutes} minutos"


# ---------------------------------------------------------------- fontes


def fetch_leads(conn: Connection, company_id: UUID) -> list[Item]:
    rows = conn.execute(
        """SELECT forms.lead_id, forms.source FROM form_leads forms
           WHERE forms.company_id = %s AND NOT EXISTS (
               SELECT 1 FROM crm_records crm
               WHERE crm.company_id = forms.company_id AND crm.form_lead_id = forms.lead_id)
           ORDER BY forms.lead_id""",
        (company_id,),
    ).fetchall()
    return [
        Item(
            external_id=f"lead:{row['lead_id']}",
            sender=row["source"],
            subject=f"Lead {row['lead_id']} fora do CRM",
            body=f"O lead {row['lead_id']}, do formulário {row['source']}, ainda não está no CRM.",
        )
        for row in rows
    ]


def fetch_campaign(conn: Connection, company_id: UUID) -> list[Item]:
    result = campaign_failures(conn, company_id)
    return [
        Item(
            external_id=f"send:{row['lead_id']}:{row['campaign']}",
            sender=f"{row['name']} <{row['email']}>",
            subject=f"Disparo da campanha {row['campaign']} falhou",
            body=(
                f"O e-mail da campanha {row['campaign']} para {row['name']} ({row['email']}) "
                f"falhou: {row['error']}. "
                + ("O lead está no CRM." if row["in_crm"] else "O lead não está no CRM.")
            ),
        )
        for row in result["rows"]
    ]


Fetch = Callable[[Connection, UUID], list[Item]]
# inbox não é lida: os eventos chegam pelo endpoint de entrada.
SOURCES: dict[str, Fetch] = {"leads": fetch_leads, "campaign": fetch_campaign}


# ---------------------------------------------------------------- proposta no chat


def proposal(decision: WatchRequest) -> tuple[str, str, dict[str, Any] | None]:
    """Texto, tipo e payload da resposta do bot a um pedido de vigia."""
    if decision.source == "outro":
        return (
            "Qual fonte devo monitorar? Para acompanhar um site com buscas periódicas, "
            "informe o link ou tema e a frequência que você quer.",
            "text", None,
        )
    if decision.source in FUTURE_SOURCES:
        place = FUTURE_SOURCES[decision.source]
        return (
            f"Ainda não consigo ler {place}: essa integração está chegando ao ZaiZai. Assim que "
            "ela estiver ligada, eu fico de olho o tempo todo e te chamo com um resumo e um "
            "rascunho de resposta quando aparecer algo urgente. Hoje eu já consigo vigiar os "
            "leads do CRM, os disparos da campanha e os avisos que um sistema mandar para o meu "
            "endereço de entrada.",
            "text",
            None,
        )
    label = SOURCE_LABELS[decision.source]
    payload = {
        "status": "proposed",
        "source": decision.source,
        "label": label,
        "what": decision.what,
        "urgent_when": decision.urgent_when,
        "interval_minutes": decision.interval_minutes,
    }
    content = (
        f"Posso ficar de olho em “{decision.what}” "
        f"{every(decision.interval_minutes)}, mesmo com o app fechado. Quando aparecer algo "
        "urgente, eu te chamo com o que aconteceu e um rascunho de resposta. Confirme para eu "
        "começar."
    )
    return content, "watch", payload


def new_key() -> tuple[str, str]:
    key = "zzw_" + secrets.token_urlsafe(24)
    return key, hashlib.sha256(key.encode()).hexdigest()


def confirm(conn: Connection, company_id: UUID, user_id: UUID, message_id: int) -> dict:
    """Liga o vigia proposto no card. Devolve o vigia e, para inbox, a chave (só desta vez)."""
    message = conn.execute(
        """SELECT m.id, m.payload, m.conversation_id, m.bot_name FROM messages m
           JOIN conversations c ON c.id = m.conversation_id
           WHERE m.id = %s AND m.kind = 'watch' AND c.company_id = %s AND c.user_id = %s
               AND m.id > c.cleared_through_message_id
           FOR UPDATE OF m""",
        (message_id, company_id, user_id),
    ).fetchone()
    if message is None:
        raise WatchError(404, "Proposta de vigia não encontrada.")
    payload = message["payload"]
    if payload.get("status") == "active" and payload.get("watch_id"):
        return {"watch": watch_row(conn, UUID(payload["watch_id"])), "key": None}
    if payload.get("status") != "proposed":
        raise WatchError(409, "Essa proposta foi cancelada. Peça de novo no chat.")
    created = create(
        conn, message["conversation_id"], message["bot_name"], payload["source"], payload["what"],
        payload["urgent_when"], payload["interval_minutes"],
    )
    conn.execute(
        """UPDATE messages SET payload = payload || jsonb_build_object(
               'status', 'active', 'watch_id', %s::text) WHERE id = %s""",
        (created["watch"]["id"], message_id),
    )
    return created


def create(
    conn: Connection, conversation_id: UUID, bot_name: str | None, source: str, what: str,
    urgent_when: str, interval_minutes: int,
) -> dict:
    """Liga (ou religa) um vigia e avisa na conversa do bot."""
    key, token_hash = (None, None)
    if source == "inbox":
        key, token_hash = new_key()
    row = conn.execute(
        """INSERT INTO watches (conversation_id, source, what, urgent_when, interval_minutes,
                               token_hash)
           VALUES (%s, %s, %s, %s, %s, %s)
           ON CONFLICT (conversation_id, source, what) DO UPDATE SET
               urgent_when = excluded.urgent_when, interval_minutes = excluded.interval_minutes,
               active = true, next_run_at = clock_timestamp(), last_error = NULL,
               hold_until = NULL, token_hash = coalesce(excluded.token_hash, watches.token_hash)
           RETURNING id""",
        (conversation_id, source, what, urgent_when, interval_minutes, token_hash),
    ).fetchone()
    assert row is not None
    text = (
        f"Vigia ligado: estou de olho em “{what}” "
        f"{every(interval_minutes)}. Se aparecer algo urgente, te chamo aqui e no "
        "celular. O resto vai no resumo do fim do dia. Você pausa ou ajusta em Vigias."
    )
    if source == "inbox":
        text += " Em Vigias está o endereço de entrada para o seu sistema mandar os avisos."
    post(conn, conversation_id, text, bot_name)
    return {"watch": watch_row(conn, row["id"]), "key": key}


def cancel(conn: Connection, company_id: UUID, user_id: UUID, message_id: int) -> None:
    updated = conn.execute(
        """UPDATE messages m SET payload = m.payload || '{"status": "cancelled"}'::jsonb
           FROM conversations c
           WHERE c.id = m.conversation_id AND m.id = %s AND m.kind = 'watch'
               AND c.company_id = %s AND c.user_id = %s AND m.payload->>'status' = 'proposed'
           RETURNING m.id""",
        (message_id, company_id, user_id),
    ).fetchone()
    if updated is None:
        raise WatchError(404, "Proposta de vigia não encontrada.")


# ---------------------------------------------------------------- gestão


WATCH_COLUMNS = """w.id, w.source, w.what, w.urgent_when, w.interval_minutes, w.active,
    w.next_run_at, w.last_run_at, w.last_error, w.hold_until, w.created_at,
    w.token_hash IS NOT NULL AS has_key,
    coalesce(w.hold_until > clock_timestamp(), false) AS held, c.bot_id, coalesce(b.name, %s) AS bot_name,
    (SELECT count(*) FROM watch_events e WHERE e.watch_id = w.id AND e.status = 'urgent')
        AS open_alerts,
    (SELECT count(*) FROM watch_events e WHERE e.watch_id = w.id
        AND e.received_at >= clock_timestamp() - interval '1 day') AS events_today,
    (SELECT max(e.received_at) FROM watch_events e WHERE e.watch_id = w.id) AS last_event_at"""


def watch_row(conn: Connection, watch_id: UUID) -> dict:
    row = conn.execute(
        f"""SELECT {WATCH_COLUMNS} FROM watches w
            JOIN conversations c ON c.id = w.conversation_id LEFT JOIN bots b ON b.id = c.bot_id
            WHERE w.id = %s""",
        (HANNI_NAME, watch_id),
    ).fetchone()
    assert row is not None
    return row


def owned(conn: Connection, company_id: UUID, user_id: UUID, watch_id: UUID) -> dict:
    row = conn.execute(
        """SELECT w.id, w.source, w.conversation_id FROM watches w
           JOIN conversations c ON c.id = w.conversation_id
           WHERE w.id = %s AND c.company_id = %s AND c.user_id = %s FOR UPDATE OF w""",
        (watch_id, company_id, user_id),
    ).fetchone()
    if row is None:
        raise WatchError(404, "Vigia não encontrado.")
    return row


def listing(conn: Connection, company_id: UUID, user_id: UUID) -> dict:
    watches = conn.execute(
        f"""SELECT {WATCH_COLUMNS} FROM watches w
            JOIN conversations c ON c.id = w.conversation_id LEFT JOIN bots b ON b.id = c.bot_id
            WHERE c.company_id = %s AND c.user_id = %s
            ORDER BY w.active DESC, w.created_at""",
        (HANNI_NAME, company_id, user_id),
    ).fetchall()
    alerts = conn.execute(
        """SELECT e.id, e.watch_id, e.sender, e.subject, e.summary, e.why, e.draft,
                  e.received_at, e.message_id, w.what, c.bot_id, coalesce(b.name, %s) AS bot_name
           FROM watch_events e JOIN watches w ON w.id = e.watch_id
           JOIN conversations c ON c.id = w.conversation_id LEFT JOIN bots b ON b.id = c.bot_id
           WHERE c.company_id = %s AND c.user_id = %s AND e.status = 'urgent'
           ORDER BY e.id DESC LIMIT 50""",
        (HANNI_NAME, company_id, user_id),
    ).fetchall()
    return {"watches": watches, "alerts": alerts}


def update(
    conn: Connection,
    company_id: UUID,
    user_id: UUID,
    watch_id: UUID,
    *,
    active: bool | None = None,
    urgent_when: str | None = None,
    interval_minutes: int | None = None,
) -> dict:
    owned(conn, company_id, user_id, watch_id)
    conn.execute(
        """UPDATE watches SET
               active = coalesce(%s, active),
               urgent_when = coalesce(%s, urgent_when),
               interval_minutes = coalesce(%s, interval_minutes),
               next_run_at = CASE WHEN %s IS TRUE AND NOT active
                   THEN clock_timestamp() ELSE next_run_at END,
               hold_until = CASE WHEN %s IS TRUE THEN NULL ELSE hold_until END,
               last_error = CASE WHEN %s IS TRUE THEN NULL ELSE last_error END
           WHERE id = %s""",
        (active, urgent_when, interval_minutes, active, active, active, watch_id),
    )
    return watch_row(conn, watch_id)


def delete(conn: Connection, company_id: UUID, user_id: UUID, watch_id: UUID) -> None:
    owned(conn, company_id, user_id, watch_id)
    conn.execute(
        """UPDATE messages m SET payload = m.payload || '{"status": "removed"}'::jsonb
           FROM watch_events e
           WHERE e.watch_id = %s AND e.message_id = m.id AND e.status = 'urgent'""",
        (watch_id,),
    )
    conn.execute("DELETE FROM watches WHERE id = %s", (watch_id,))


def rotate_key(conn: Connection, company_id: UUID, user_id: UUID, watch_id: UUID) -> str:
    row = owned(conn, company_id, user_id, watch_id)
    if row["source"] != "inbox":
        raise WatchError(409, "Só o vigia do endereço de entrada tem chave.")
    key, token_hash = new_key()
    conn.execute("UPDATE watches SET token_hash = %s WHERE id = %s", (token_hash, watch_id))
    return key


SAMPLE = Item(
    external_id="",
    sender="Carla Mendes <carla@clientegrande.com.br>",
    subject="URGENTE: pedido 4821 parado e entrega amanhã",
    body=(
        "Oi! O pedido 4821 ainda aparece como parado no sistema e a nossa entrega é amanhã de "
        "manhã. Se não sair hoje, vamos ter que cancelar. Consegue me confirmar até as 17h?"
    ),
)


def test_event(conn: Connection, company_id: UUID, user_id: UUID, watch_id: UUID) -> None:
    """Manda um evento de exemplo para ver o alerta funcionando de ponta a ponta."""
    owned(conn, company_id, user_id, watch_id)
    store(conn, watch_id, [replace(SAMPLE, external_id="teste:" + secrets.token_hex(6))])
    conn.execute("UPDATE watches SET hold_until = NULL WHERE id = %s", (watch_id,))


def resolve(
    conn: Connection, company_id: UUID, user_id: UUID, event_id: int, status: str
) -> dict:
    """A pessoa resolveu o alerta ou disse que não era urgente (o vigia aprende com isso)."""
    row = conn.execute(
        """UPDATE watch_events e SET status = %s
           FROM watches w JOIN conversations c ON c.id = w.conversation_id
           WHERE w.id = e.watch_id AND e.id = %s AND c.company_id = %s AND c.user_id = %s
               AND e.status IN ('urgent', 'resolved', 'dismissed')
           RETURNING e.id, e.status, e.message_id""",
        (status, event_id, company_id, user_id),
    ).fetchone()
    if row is None:
        raise WatchError(404, "Alerta não encontrado.")
    if row["message_id"]:
        conn.execute(
            "UPDATE messages SET payload = payload || jsonb_build_object('status', %s::text) "
            "WHERE id = %s",
            (status, row["message_id"]),
        )
    return {"id": row["id"], "status": row["status"]}


# ---------------------------------------------------------------- entrada de fora


def ingest(conn: Connection, watch_id: UUID, key: str, item: Item) -> bool:
    """Recebe um evento pelo endpoint de entrada. Devolve False se já tinha chegado."""
    row = conn.execute(
        """SELECT w.token_hash, w.active, w.source, u.disabled_at, co.suspended_at,
                  company_closed(co.plan_status, co.trial_ends_at) AS closed
           FROM watches w JOIN conversations c ON c.id = w.conversation_id
           JOIN users u ON u.id = c.user_id JOIN companies co ON co.id = c.company_id
           WHERE w.id = %s FOR UPDATE OF w""",
        (watch_id,),
    ).fetchone()
    digest = hashlib.sha256(key.encode()).hexdigest()
    if row is None or not row["token_hash"] or not hmac.compare_digest(row["token_hash"], digest):
        raise WatchError(401, "Chave do vigia inválida.")
    if row["source"] != "inbox":
        raise WatchError(409, "Este vigia não recebe eventos de fora.")
    if not row["active"] or row["disabled_at"] or row["suspended_at"] or row["closed"]:
        raise WatchError(409, "Este vigia está pausado.")
    recent = conn.execute(
        """SELECT count(*) AS n FROM watch_events
           WHERE watch_id = %s AND received_at >= clock_timestamp() - interval '1 hour'""",
        (watch_id,),
    ).fetchone()
    assert recent is not None
    if recent["n"] >= HOOK_PER_HOUR:
        raise WatchError(429, "Muitos eventos nesta hora. Tente de novo mais tarde.")
    return store(conn, watch_id, [item]) == 1


def store(conn: Connection, watch_id: UUID, items: list[Item], *, seen: bool = False) -> int:
    """Guarda os itens novos. seen: já existiam antes do vigia, ficam fora da triagem."""
    added = 0
    for item in items:
        row = conn.execute(
            """INSERT INTO watch_events (watch_id, external_id, sender, subject, body, status,
                                        digested)
               VALUES (%s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (watch_id, external_id) DO NOTHING RETURNING id""",
            (
                watch_id,
                item.external_id[:200],
                item.sender[:200],
                item.subject[:300],
                item.body[:8000],
                "routine" if seen else "new",
                seen,
            ),
        ).fetchone()
        added += row is not None
    return added


# ---------------------------------------------------------------- worker


DUE = """SELECT w.id, w.source, w.what, w.last_run_at, w.digest_on, w.conversation_id,
                c.company_id, coalesce(b.name, %(guide)s) AS bot_name,
                (clock_timestamp() AT TIME ZONE %(tz)s)::date AS today,
                extract(hour FROM clock_timestamp() AT TIME ZONE %(tz)s) AS hour
         FROM watches w JOIN conversations c ON c.id = w.conversation_id
         JOIN users u ON u.id = c.user_id JOIN companies co ON co.id = c.company_id
         LEFT JOIN bots b ON b.id = c.bot_id
         WHERE w.active AND w.next_run_at <= clock_timestamp()
             AND u.disabled_at IS NULL AND co.suspended_at IS NULL
             AND NOT company_closed(co.plan_status, co.trial_ends_at)
             AND (NOT co.is_demo OR %(demo)s)
         ORDER BY w.next_run_at LIMIT 1 FOR UPDATE OF w SKIP LOCKED"""


def poll_one(conn: Connection, demo: bool) -> bool:
    """Lê a fonte de um vigia vencido e guarda o que for novo. Também solta o resumo do dia."""
    with conn.transaction():
        watch = conn.execute(
            DUE, {"guide": HANNI_NAME, "tz": usage.TIMEZONE, "demo": demo}
        ).fetchone()
        if watch is None:
            return False
        error = None
        fetch = SOURCES.get(watch["source"])
        if fetch is not None:
            try:
                with conn.transaction():
                    items = fetch(conn, watch["company_id"])
                    if watch["last_run_at"] is None:
                        # Primeira leitura: o que é recente passa pela triagem, o resto é histórico.
                        store(conn, watch["id"], items[FIRST_RUN_TRIAGE:], seen=True)
                        items = items[:FIRST_RUN_TRIAGE]
                    store(conn, watch["id"], items)
            except Exception:
                logger.exception("Falha ao ler a fonte do vigia %s", watch["id"])
                error = "Não consegui ler a fonte agora. Tento de novo no próximo intervalo."
        if watch["hour"] >= DIGEST_HOUR and watch["digest_on"] != watch["today"]:
            digest(conn, watch)
        conn.execute(
            """UPDATE watches SET last_run_at = clock_timestamp(), last_error = %s,
                   next_run_at = clock_timestamp() + interval_minutes * interval '1 minute'
               WHERE id = %s""",
            (error, watch["id"]),
        )
        return True


def digest(conn: Connection, watch: dict) -> None:
    rows = conn.execute(
        """UPDATE watch_events SET digested = true
           WHERE watch_id = %s AND status = 'routine' AND NOT digested
           RETURNING sender, subject, summary""",
        (watch["id"],),
    ).fetchall()
    conn.execute("UPDATE watches SET digest_on = %s WHERE id = %s", (watch["today"], watch["id"]))
    if not rows:
        return
    lines = [
        f"• {row['summary'] or row['subject']}" + (f" ({row['sender']})" if row["sender"] else "")
        for row in rows[:10]
    ]
    more = f"\n…e mais {len(rows) - 10}." if len(rows) > 10 else ""
    count = len(rows)
    post(
        conn,
        watch["conversation_id"],
        f"Resumo do dia de “{watch['what']}”: {count} "
        f"{'coisa chegou' if count == 1 else 'coisas chegaram'} sem urgência.\n"
        + "\n".join(lines)
        + more,
        watch["bot_name"],
    )


PENDING = """SELECT e.id, e.watch_id, e.sender, e.subject, e.body, e.received_at, e.attempts,
                    w.what, w.urgent_when, w.source, w.conversation_id,
                    c.company_id, c.user_id, c.bot_id, co.allow_external_ai,
                    b.name, b.instructions, b.focus, b.tone, b.model_tier, b.skills
             FROM watch_events e JOIN watches w ON w.id = e.watch_id
             JOIN conversations c ON c.id = w.conversation_id
             JOIN users u ON u.id = c.user_id JOIN companies co ON co.id = c.company_id
             LEFT JOIN bots b ON b.id = c.bot_id
             WHERE e.status = 'new' AND w.active
                 AND (w.hold_until IS NULL OR w.hold_until <= clock_timestamp())
                 AND u.disabled_at IS NULL AND co.suspended_at IS NULL
             AND NOT company_closed(co.plan_status, co.trial_ends_at)
                 AND (NOT co.is_demo OR %s)
             ORDER BY e.id LIMIT 1 FOR UPDATE OF e SKIP LOCKED"""


def builder(
    conn: Connection, company_id: UUID, user_id: UUID, allow_external_ai: bool
) -> tuple[Callable[[str], LLMProvider], bool]:
    """O mesmo provedor que o chat usaria para essa pessoa, e se a chave é dela."""
    owner = IntegrationOwner(company_id, user_id)
    return workspace_provider(owner, active_integration(conn, owner), allow_external_ai)


def hold(conn: Connection, watch_id: UUID, minutes: int, error: str) -> None:
    conn.execute(
        """UPDATE watches SET hold_until = clock_timestamp() + %s * interval '1 minute',
               last_error = %s WHERE id = %s""",
        (minutes, error, watch_id),
    )


def triage_one(conn: Connection, demo: bool) -> bool:
    """Decide se um evento novo é urgente; se for, chama a pessoa com resumo e rascunho."""
    with conn.transaction():
        event = conn.execute(PENDING, (demo,)).fetchone()
        if event is None:
            return False
        bot_id = event["bot_id"]
        profile = (
            BotProfile(
                name=event["name"],
                instructions=event["instructions"],
                focus=event["focus"],
                tone=event["tone"],
                model_tier=event["model_tier"],
                skills=event["skills"],
            )
            if bot_id
            else BotProfile(name=HANNI_NAME, instructions="", focus="custom", tone="friendly")
        ).with_skills()
        examples = [
            row["subject"]
            for row in conn.execute(
                """SELECT subject FROM watch_events WHERE watch_id = %s AND status = 'dismissed'
                       AND subject <> '' ORDER BY id DESC LIMIT 5""",
                (event["watch_id"],),
            ).fetchall()
        ]
        context = TriageContext(
            bot=profile,
            what=event["what"],
            urgent_when=event["urgent_when"],
            event=WatchEvent(
                source=SOURCE_LABELS.get(event["source"]) or str(event["source"]),
                sender=event["sender"],
                subject=event["subject"],
                body=event["body"],
                received_at=event["received_at"].isoformat(),
            ),
            company=memory.company_text(conn, event["company_id"], event["user_id"]),
            not_urgent_examples=examples,
        )
        build, byok = builder(
            conn, event["company_id"], event["user_id"], event["allow_external_ai"]
        )
        meter = credits.Meter(conn, event["company_id"], event["user_id"], byok)
        try:
            plan = meter.plan("rapido")
        except credits.LimitReached as exc:
            hold(conn, event["watch_id"], 30, str(exc))
            return True

        alert = None
        alert_plan = None
        with usage.recording() as calls:
            try:
                triage = build(plan.tier).triage(context)
                mark = len(calls)
                if triage.urgent:
                    try:
                        alert_plan = meter.plan(profile.model_tier)
                    except credits.LimitReached:
                        alert_plan = None
                    if alert_plan is not None:
                        alert = build(alert_plan.tier).alert(context)
            except ProviderError as exc:
                attempts = event["attempts"] + 1
                if attempts >= MAX_ATTEMPTS:
                    conn.execute(
                        """UPDATE watch_events SET status = 'routine', attempts = %s,
                               summary = %s, triaged_at = clock_timestamp() WHERE id = %s""",
                        (attempts, "Não consegui analisar este item.", event["id"]),
                    )
                else:
                    conn.execute(
                        "UPDATE watch_events SET attempts = %s WHERE id = %s",
                        (attempts, event["id"]),
                    )
                hold(conn, event["watch_id"], 5, str(exc))
                return True
            finally:
                usage.save(conn, event["company_id"], event["user_id"], bot_id, calls)
            meter.charge(
                plan,
                credits.credits_for(plan.tier, calls[:mark], credits.TYPICAL_TRIAGE),
                bot_id,
                "watch",
            )
            if alert_plan is not None:
                meter.charge(
                    alert_plan,
                    credits.credits_for(alert_plan.tier, calls[mark:], credits.TYPICAL_SUGGEST),
                    bot_id,
                    "watch",
                )

        if not triage.urgent:
            conn.execute(
                """UPDATE watch_events SET status = 'routine', summary = %s,
                       triaged_at = clock_timestamp() WHERE id = %s""",
                (triage.summary or event["subject"], event["id"]),
            )
            return True

        summary = alert.summary if alert else (triage.summary or event["subject"])
        why = alert.why if alert else ""
        draft = alert.draft if alert else ""
        payload = {
            "status": "urgent",
            "event_id": event["id"],
            "watch_id": str(event["watch_id"]),
            "what": event["what"],
            "source": event["source"],
            "sender": event["sender"],
            "subject": event["subject"],
            "summary": summary,
            "why": why,
            "draft": draft,
            "received_at": event["received_at"].isoformat(),
            "no_credits": alert is None,
        }
        message_id = post(
            conn,
            event["conversation_id"],
            f"Urgente: {summary}",
            profile.name,
            "alert",
            payload,
        )
        conn.execute(
            """UPDATE watch_events SET status = 'urgent', summary = %s, why = %s, draft = %s,
                   message_id = %s, triaged_at = clock_timestamp() WHERE id = %s""",
            (summary, why, draft, message_id, event["id"]),
        )
        conn.execute("UPDATE watches SET last_error = NULL WHERE id = %s", (event["watch_id"],))
        return True


def item_from_hook(
    external_id: str | None, sender: str, subject: str, text: str
) -> Item:
    if not external_id:
        raw = json.dumps([sender, subject, text], ensure_ascii=False).encode()
        external_id = "h:" + hashlib.sha256(raw).hexdigest()[:40]
    return Item(external_id=external_id, sender=sender, subject=subject, body=text)
