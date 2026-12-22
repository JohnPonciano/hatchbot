"""Briefing matinal (Chief of Staff): um resumo só, seg–sex às 8h, na conversa principal.

Consolida o que os bots já conseguem ver — agenda de hoje, e-mails não lidos,
tarefas e a atividade autônoma da noite — sem chamada de LLM: é montagem fiel
das fontes, postada como mensagem do assistente principal.
"""

import logging
from collections.abc import Callable
from datetime import date, datetime
from types import SimpleNamespace
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx

from . import google_plugins, google_reads, initiator
from .actions import post
from .db import Connection

logger = logging.getLogger(__name__)

TIMEZONE = ZoneInfo("America/Sao_Paulo")
BRIEFING_HOUR = 8
GMAIL_LABEL_URL = "https://gmail.googleapis.com/gmail/v1/users/me/labels/INBOX"


def due_on(last_on: date | None, *, today: date, hour: int, weekday: int) -> bool:
    """Segunda a sexta, a partir das 8h, uma vez por dia."""
    return weekday < 5 and hour >= BRIEFING_HOUR and last_on != today


def format_briefing(*, agenda: str, unread: int | None, tasks: str, overnight: str) -> str:
    lines = ["☀️ **Bom dia! Seu resumo de hoje**"]
    if agenda.strip():
        lines += ["", "**Agenda de hoje**", agenda.strip()]
    if unread is not None:
        lines += ["", f"**E-mails:** {unread} não lidos na caixa de entrada."]
    if tasks.strip():
        lines += ["", "**Tarefas**", tasks.strip()]
    if overnight.strip():
        lines += ["", overnight.strip()]
    if len(lines) == 1:
        lines.append("\nNada urgente por aqui. Bom dia!")
    return "\n".join(lines)


def _first_bot_with(conn: Connection, user, product: str) -> UUID | None:
    row = conn.execute(
        """SELECT bot_id FROM google_bot_access
           WHERE company_id = %s AND user_id = %s AND %s = ANY(products)
           ORDER BY bot_id LIMIT 1""",
        (user["company_id"], user["id"], product),
    ).fetchone()
    return row["bot_id"] if row else None


def _google_lines(conn: Connection, user, product: str, tool_name: str, arguments: dict,
                  lines_of: Callable[[str], list[str]], limit: int = 8) -> str:
    bot_id = _first_bot_with(conn, user, product)
    if bot_id is None:
        return ""
    try:
        result = google_plugins.run(conn, user["company_id"], user["id"], bot_id, tool_name, arguments)
    except Exception:  # noqa: BLE001 - seção que falhar não derruba o briefing
        logger.warning("briefing: %s indisponível para %s", tool_name, user["id"], exc_info=True)
        return ""
    if result.error:
        return ""
    # O Google responde em JSON: vira uma lista legível, porque aqui nenhum modelo reescreve.
    lines = lines_of(result.result)
    more = [f"- e mais {len(lines) - limit}"] if len(lines) > limit else []
    return "\n".join(lines[:limit] + more)


def _unread_email_count(conn: Connection, user) -> int | None:
    try:
        token = google_plugins._access_token(conn, user["company_id"], user["id"])  # noqa: SLF001
        with httpx.Client(timeout=10, trust_env=False) as client:
            response = client.get(
                GMAIL_LABEL_URL, headers={"Authorization": f"Bearer {token}"})
            response.raise_for_status()
            return int(response.json().get("messagesUnread"))
    except Exception:  # noqa: BLE001
        logger.warning("briefing: contagem de e-mails falhou", exc_info=True)
        return None


def _overnight(conn: Connection, user) -> str:
    jobs = conn.execute(
        """SELECT j.kind, count(*) AS n FROM agent_jobs j
           JOIN conversations c ON c.id = j.conversation_id
           WHERE c.company_id = %s AND c.user_id = %s AND j.state = 'finished'
             AND j.created_at >= clock_timestamp() - interval '24 hours'
           GROUP BY j.kind ORDER BY n DESC""",
        (user["company_id"], user["id"]),
    ).fetchall()
    labels = {"routine": "rotinas", "delegate": "delegações", "watch": "vigias",
              "browse": "navegações", "mcp": "ferramentas", "google": "ações no Google",
              "dev": "códigos", "dev_push": "publicações"}
    parts = [f"{row['n']} {labels.get(row['kind'], row['kind'])}" for row in jobs]
    unread = conn.execute(
        """SELECT count(*) AS n FROM notifications n
           JOIN executions e ON e.task_id = n.task_id
           JOIN tasks t ON t.id = e.task_id
           WHERE t.user_id = %s AND n.read_at IS NULL""",
        (user["id"],),
    ).fetchone()
    if unread and unread["n"]:
        parts.append(f"{unread['n']} avisos não lidos")
    return f"**Durante a noite:** {', '.join(parts)}." if parts else ""


def compose(conn: Connection, user) -> str:
    try:
        overnight = _overnight(conn, user)
    except Exception:  # noqa: BLE001 - seção quebrada não derruba o briefing inteiro
        logger.warning("briefing: atividade da noite indisponível", exc_info=True)
        overnight = ""
    today = datetime.now(TIMEZONE).date().isoformat()
    return format_briefing(
        agenda=_google_lines(conn, user, "agenda", "agenda_consultar", {"inicio": today, "fim": today},
                             google_reads.agenda_lines),
        unread=_unread_email_count(conn, user),
        tasks=_google_lines(conn, user, "tasks", "tarefas_listar", {}, google_reads.task_lines),
        overnight=overnight,
    )


def send_due(conn: Connection, now: datetime | None = None) -> bool:
    """Posta o briefing de quem está devendo o de hoje. Devolve se algo foi enviado."""
    from .api import conversation_for
    from .providers import HANNI_NAME

    local = now or datetime.now(TIMEZONE)
    if local.weekday() >= 5 or local.hour < BRIEFING_HOUR:
        return False
    today = local.date()
    # Leitura em transação própria: um SELECT solto abre transação implícita, e o
    # `with conn.transaction()` abaixo vira só savepoint — nada commita e a linha de
    # `users` fica travada (login caía em lock timeout).
    with conn.transaction():
        users = conn.execute(
            """SELECT u.id, u.company_id, u.last_briefing_on FROM users u
               JOIN companies c ON c.id = u.company_id
               WHERE u.briefing_enabled AND NOT u.is_space AND u.disabled_at IS NULL
                 AND (u.last_briefing_on IS DISTINCT FROM %s::date)
                 AND NOT c.is_demo AND c.suspended_at IS NULL AND NOT company_closed(c.plan_status, c.trial_ends_at)""",
            (today,),
        ).fetchall()
    sent = False
    for user in users:
        if not due_on(user["last_briefing_on"], today=today, hour=local.hour, weekday=local.weekday()):
            continue
        with initiator.initiator_scope("system"):
            with conn.transaction():
                text = compose(conn, user)
                owner = SimpleNamespace(id=user["id"], company_id=user["company_id"])
                conversation_id = conversation_for(conn, owner, None)
                post(conn, conversation_id, text, HANNI_NAME, "text")
                conn.execute(
                    "UPDATE users SET last_briefing_on = %s WHERE id = %s",
                    (today, user["id"]),
                )
        sent = True
    return sent
