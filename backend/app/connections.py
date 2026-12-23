"""Saúde das conexões: saber que o WhatsApp do bot caiu antes de a loja perder cliente.

Uma conexão passa a ser acompanhada quando alguém vê o bot dentro do app. Depois o worker confere de
hora em hora, em horário comercial, sem IA e sem abrir conversa. Caiu, avisa uma vez.
"""

import logging
from datetime import datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from . import browser, events, store_team, usage
from .actions import post
from .db import Connection

logger = logging.getLogger(__name__)

CHECK_MINUTES = 60
BUSY_MINUTES = 10
# Uma página lenta não é queda: só a terceira falha seguida conta.
FAILURES_TO_DOWN = 3
ALERT_HOURS = 4
OPENS, CLOSES = 8, 20


def business_hours(now: datetime | None = None) -> bool:
    local = (now or datetime.now(ZoneInfo(usage.TIMEZONE))).astimezone(ZoneInfo(usage.TIMEZONE))
    return local.weekday() < 6 and OPENS <= local.hour < CLOSES


def record(conn: Connection, bot_id: UUID, app: str, status: str, *, waiting: int | None = None,
           told: bool = False) -> None:
    """Guarda o que foi visto agora. Roda na transação de quem chama.

    told: a pessoa já está sendo avisada por outro caminho (o cartão de login do bot)."""
    owner = conn.execute("SELECT company_id, user_id FROM bots WHERE id = %s", (bot_id,)).fetchone()
    if owner is None:
        return
    if status == "connected":
        created = conn.execute(
            """INSERT INTO bot_connections (bot_id, app, status, waiting) VALUES (%s, %s, 'connected', %s)
               ON CONFLICT DO NOTHING RETURNING bot_id""", (bot_id, app, waiting),
        ).fetchone()
        if created:
            events.emit(conn, owner["company_id"], owner["user_id"], "app_connected", bot_id, app=app)
            store_team.suggest_routine(conn, bot_id, app)
            return
    before = conn.execute(
        "SELECT status FROM bot_connections WHERE bot_id = %s AND app = %s FOR UPDATE", (bot_id, app),
    ).fetchone()
    if before is None:
        # Nunca entrou nesta conta: não há conexão para cair.
        return
    if before["status"] == "new" and status != "connected":
        # Ainda lendo o QR code: olha de novo logo, e desiste em 2 horas. "Conferir agora" sempre vale.
        conn.execute(
            """UPDATE bot_connections SET checked_at = clock_timestamp(), failures = 0, asked = false,
                   next_check_at = CASE WHEN since > clock_timestamp() - interval '2 hours'
                       THEN clock_timestamp() + %s * interval '1 minute' ELSE 'infinity' END
               WHERE bot_id = %s AND app = %s""", (BUSY_MINUTES, bot_id, app))
        return
    changed = before["status"] != status
    conn.execute(
        """UPDATE bot_connections SET status = %(status)s, checked_at = clock_timestamp(), failures = 0, asked = false,
               since = CASE WHEN %(changed)s THEN clock_timestamp() ELSE since END,
               waiting = CASE WHEN %(status)s = 'connected' THEN coalesce(%(waiting)s, waiting) END,
               next_check_at = clock_timestamp() + %(minutes)s * interval '1 minute'
           WHERE bot_id = %(bot)s AND app = %(app)s""",
        {"status": status, "changed": changed, "waiting": waiting, "minutes": CHECK_MINUTES, "bot": bot_id, "app": app},
    )
    if told and status == "needs_login":
        conn.execute(
            """UPDATE bot_connections SET alerted_for = since, alerted_at = clock_timestamp()
               WHERE bot_id = %s AND app = %s AND alerted_for IS DISTINCT FROM since""", (bot_id, app))
    if before["status"] == "new":
        events.emit(conn, owner["company_id"], owner["user_id"], "app_connected", bot_id, app=app)
        store_team.suggest_routine(conn, bot_id, app)
    elif changed and "connected" in (status, before["status"]):
        events.emit(conn, owner["company_id"], owner["user_id"],
                    "connection_up" if status == "connected" else "connection_down", bot_id, app=app, status=status)


def seen(conn: Connection, bot_id: UUID, status: browser.BrowserStatus) -> browser.BrowserStatus:
    """O login do WhatsApp não fica em cookie: quem sabe se ele está conectado é a conferência."""
    with conn.transaction():
        apps = {row["app"] for row in conn.execute(
            "SELECT app FROM bot_connections WHERE bot_id = %s AND status = 'connected'", (bot_id,)).fetchall()}
    if "whatsapp" in apps:
        for item in status.apps:
            item.connected = item.connected or item.id == "whatsapp"
    return status


def waiting_in(result: dict[str, Any]) -> int:
    items = result.get("items")
    if isinstance(items, list) and items:
        return len(items)
    try:
        return max(0, int(result.get("unread") or 0))
    except (TypeError, ValueError):
        return 0


def apply(conn: Connection, bot_id: UUID, app: str, result: dict[str, Any]) -> None:
    status = result.get("status")
    if status == "ok":
        record(conn, bot_id, app, "connected", waiting=waiting_in(result))
    elif status == "needs_login":
        record(conn, bot_id, app, "needs_login")
    elif status == "gone":
        conn.execute("DELETE FROM bot_connections WHERE bot_id = %s", (bot_id,))
    elif status == "busy":
        conn.execute(
            """UPDATE bot_connections SET next_check_at = clock_timestamp() + %s * interval '1 minute'
               WHERE bot_id = %s AND app = %s""", (BUSY_MINUTES, bot_id, app))
    else:
        row = conn.execute(
            """UPDATE bot_connections SET failures = failures + 1, asked = false,
                   next_check_at = clock_timestamp() + %s * interval '1 minute'
               WHERE bot_id = %s AND app = %s RETURNING failures, status""", (BUSY_MINUTES, bot_id, app),
        ).fetchone()
        # Sessão que já pedia login continua pedindo: "fora do ar" esconderia o que fazer.
        if row and row["failures"] >= FAILURES_TO_DOWN and row["status"] == "connected":
            record(conn, bot_id, app, "down")


def run(conn: Connection, item: dict[str, Any]) -> None:
    """Liga o navegador do bot fora de transação e registra o que viu."""
    try:
        result = browser.check(item["bot_id"], item["app"])
    except browser.BrowserUnavailable:
        logger.warning("Navegador indisponível na conferência da conexão do bot %s", item["bot_id"])
        result = {"status": "unavailable"}
    with conn.transaction():
        apply(conn, item["bot_id"], item["app"], result)


def due(conn: Connection, demo: bool, busy_bots: list[UUID], now: datetime | None = None) -> dict[str, Any] | None:
    """Reserva a próxima conferência vencida. A próxima já fica marcada, então duas não se repetem."""
    with conn.transaction():
        return conn.execute(
            """UPDATE bot_connections k SET next_check_at = clock_timestamp() + %s * interval '1 minute'
               FROM (SELECT x.bot_id, x.app FROM bot_connections x JOIN bots b ON b.id = x.bot_id
                     JOIN users u ON u.id = b.user_id JOIN companies c ON c.id = b.company_id
                     WHERE (x.next_check_at <= clock_timestamp() AND %s OR x.asked)
                         AND NOT x.bot_id = ANY(%s::uuid[])
                         AND u.disabled_at IS NULL AND c.suspended_at IS NULL AND NOT company_closed(c.plan_status, c.trial_ends_at) AND (NOT c.is_demo OR %s)
                     ORDER BY x.asked DESC, x.next_check_at LIMIT 1 FOR UPDATE OF x SKIP LOCKED) next
               WHERE k.bot_id = next.bot_id AND k.app = next.app RETURNING k.bot_id, k.app""",
            (CHECK_MINUTES, business_hours(now), busy_bots, demo),
        ).fetchone()


def alert_one(conn: Connection, now: datetime | None = None) -> bool:
    """Avisa uma queda por vez, só em horário comercial e no máximo uma a cada 4 horas por app."""
    from .api import conversation_for
    from .computer import label

    if not business_hours(now):
        return False
    with conn.transaction():
        row = conn.execute(
            """SELECT k.bot_id, k.app, b.name, b.user_id AS id, b.company_id
               FROM bot_connections k JOIN bots b ON b.id = k.bot_id JOIN companies c ON c.id = b.company_id
               WHERE k.status = 'needs_login' AND k.alerted_for IS DISTINCT FROM k.since AND c.suspended_at IS NULL AND NOT company_closed(c.plan_status, c.trial_ends_at)
                   AND (k.alerted_at IS NULL OR k.alerted_at < clock_timestamp() - %s * interval '1 hour')
               ORDER BY k.since LIMIT 1 FOR UPDATE OF k SKIP LOCKED""", (ALERT_HOURS,),
        ).fetchone()
        if row is None:
            return False
        name = label(row["app"])
        how = "leia o QR code com o celular" if row["app"] == "whatsapp" else "entre na conta"
        conversation = conversation_for(conn, SimpleNamespace(id=row["id"], company_id=row["company_id"]), row["bot_id"])
        post(conn, conversation,
             f"O {name} desconectou e parei de ver as mensagens dos clientes. Toque em Abrir navegador, no alto "
             f"desta conversa, e {how}. Depois disso eu volto sozinho.", row["name"], payload={"push_urgent": True})
        conn.execute(
            """UPDATE bot_connections SET alerted_for = since, alerted_at = clock_timestamp()
               WHERE bot_id = %s AND app = %s""", (row["bot_id"], row["app"]))
    return True
