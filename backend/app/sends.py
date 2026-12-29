"""O registro de cada mensagem para um cliente, da aprovação ao resultado. Também é a trava do envio.

Aprovar grava o texto e a pessoa exatos na fila. Para enviar, é preciso pegar essa linha, e ela só sai da fila
uma vez: texto mudado, pessoa diferente ou segunda tentativa não acham linha nenhuma, e nada é enviado.
"""

import hashlib
import time
from typing import TYPE_CHECKING, Any
from uuid import UUID

from .db import Connection

if TYPE_CHECKING:
    from .agent import Run
    from .integrations import IntegrationOwner

PAGE = 30
# O que a tela do WhatsApp respondeu e como isso fica no registro.
RESULTS = {"sent": "sent", "pending": "unconfirmed", "uncertain": "uncertain"}
EVERY_SECONDS = 30
last_look = 0.0


def queue(conn: Connection, owner: "IntegrationOwner", approval: dict[str, Any], bot_id: UUID, bot_name: str,
          recipient: str, text: str) -> None:
    """A pessoa aprovou. Roda na transação da aprovação, junto com a tarefa que vai enviar."""
    conn.execute(
        """INSERT INTO message_sends (company_id, user_id, conversation_id, bot_id, bot_name, approval_id, approved_by,
               approver_name, recipient, body, status, key)
           SELECT %s, %s, %s, %s, %s, a.id, a.decided_by, u.name, %s, %s, 'queued', a.id::text
           FROM approvals a LEFT JOIN users u ON u.id = a.decided_by WHERE a.id = %s""",
        (owner.company_id, owner.user_id, approval["conversation_id"], bot_id, bot_name, recipient, text, approval["id"]))


def claim(run: "Run", recipient: str, text: str, approved: bool) -> UUID | None:
    """Tira da fila o envio que vai acontecer agora. None: não há autorização de pé para este texto e esta pessoa."""
    job = run.job
    with run.conn.transaction():
        if approved:
            row = run.conn.execute(
                """UPDATE message_sends SET status = 'sending', updated_at = clock_timestamp() WHERE id = (
                       SELECT id FROM message_sends WHERE company_id = %s AND user_id = %s AND conversation_id = %s
                           AND bot_id = %s AND recipient = %s AND body = %s AND status = 'queued'
                       ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING id""",
                (job.company_id, job.user_id, job.conversation_id, job.bot_id, recipient, text)).fetchone()
        else:
            key = f"{run.run_id}:{hashlib.sha256(f'{recipient}\n{text}'.encode()).hexdigest()}"
            row = run.conn.execute(
                """INSERT INTO message_sends (company_id, user_id, conversation_id, bot_id, bot_name, recipient, body, status, key)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, 'sending', %s)
                   ON CONFLICT (key) DO UPDATE SET status = 'sending', reason = NULL, updated_at = clock_timestamp()
                       WHERE message_sends.status = 'failed' RETURNING id""",
                (job.company_id, job.user_id, job.conversation_id, job.bot_id, job.profile.name, recipient, text, key),
            ).fetchone()
    return row["id"] if row else None


def finish(conn: Connection, send_id: UUID, result: str | None, reason: str = "") -> None:
    with conn.transaction():
        conn.execute(
            "UPDATE message_sends SET status = %s, reason = %s, updated_at = clock_timestamp() WHERE id = %s",
            (RESULTS.get(result or "", "failed"), reason[:300] or None, send_id))


def sweep(conn: Connection, now: float | None = None) -> None:
    """Fecha o que ficou aberto quando a tarefa parou ou o processo caiu. Nunca reenvia."""
    global last_look
    clock = time.monotonic() if now is None else now
    if last_look and clock - last_look < EVERY_SECONDS:
        return
    last_look = clock
    with conn.transaction():
        conn.execute(
            """UPDATE message_sends s SET updated_at = clock_timestamp(),
                   status = CASE s.status WHEN 'queued' THEN 'failed' ELSE 'uncertain' END,
                   reason = CASE s.status WHEN 'queued' THEN 'A tarefa parou antes do envio. Nada foi enviado.'
                       ELSE 'A tarefa parou no meio do envio. Confira a conversa antes de pedir de novo.' END
               WHERE s.status IN ('queued', 'sending') AND s.updated_at < clock_timestamp() - interval '20 seconds'
                   AND NOT EXISTS (SELECT 1 FROM followups f WHERE f.deferred_send = s.id AND f.status = 'active')
                   AND NOT EXISTS (SELECT 1 FROM agent_jobs j WHERE j.conversation_id = s.conversation_id
                       AND j.bot_id = s.bot_id AND j.kind = 'browse' AND j.state <> 'finished')""")


def listing(conn: Connection, company_id: UUID, person: UUID, before: UUID | None) -> dict[str, Any]:
    """Os envios dos bots da pessoa e dos espaços dela, do mais novo para o mais antigo."""
    from .inbox import OWNERS

    rows = conn.execute(
        f"""SELECT c.id, c.bot_name, c.app, c.recipient, c.body, c.status, c.reason, c.approver_name AS approved_by,
                   c.created_at, c.updated_at, t.name AS space
            FROM message_sends c LEFT JOIN team_spaces t ON t.owner_id = c.user_id
            WHERE c.company_id = %(company)s AND {OWNERS} AND (%(before)s::uuid IS NULL OR (c.created_at, c.id) < (
                SELECT p.created_at, p.id FROM message_sends p WHERE p.id = %(before)s AND p.company_id = %(company)s))
            ORDER BY c.created_at DESC, c.id DESC LIMIT %(limit)s""",
        {"company": company_id, "person": person, "before": before, "limit": PAGE + 1}).fetchall()
    return {"items": rows[:PAGE], "next_cursor": rows[PAGE - 1]["id"] if len(rows) > PAGE else None}
