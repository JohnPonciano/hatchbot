"""Avisos: a equipe chama a pessoa sem ser perguntada, no máximo uma vez por dia e dizendo por quê.

O que é urgente não passa por aqui: vigias e conexões caídas avisam na hora, como sempre. Estes avisos
são montados dos dados, sem chamada de IA, e nunca enviam nada a ninguém. Só a ideia da semana, que
nasce desligada, usa um bot e gasta créditos.
"""

import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import initiator
from .actions import post
from .db import Connection
from .providers import HANNI_NAME, normalize
from .usage import TIMEZONE

logger = logging.getLogger(__name__)

Topic = Literal["goal", "waiting", "approval", "idea"]
TOPICS = ("goal", "waiting", "approval", "idea")
LABELS = {"goal": "meta atrasada", "waiting": "cliente esperando resposta",
          "approval": "pedido parado esperando você", "idea": "ideias para o negócio"}
DEFAULTS: dict[str, Any] = {"enabled": True, "topics": ["goal", "waiting", "approval"], "late_percent": 10,
                            "days": "mon-sat", "start_hour": 9, "end_hour": 18, "muted": []}
LAST_WEEKDAY = {"mon-fri": 4, "mon-sat": 5, "every": 6}
# Dias até repetir o mesmo assunto. "Agora não" vale pelo menos uma semana.
REPEAT = {"goal": 7, "waiting": 1, "approval": 2, "idea": 7}
DISMISSED_DAYS = 7
STALE_DAYS = 8
MAX_MUTED = 20
# Os dados mudam devagar: o worker não precisa olhar a cada volta.
EVERY_SECONDS = 300
last_look = 0.0

Muted = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60)]


class Prefs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    topics: Annotated[list[Topic], Field(max_length=4)]
    late_percent: Annotated[int, Field(ge=1, le=90)]
    days: Literal["mon-fri", "mon-sat", "every"]
    start_hour: Annotated[int, Field(ge=0, le=22)]
    end_hour: Annotated[int, Field(ge=1, le=23)]
    muted: Annotated[list[Muted], Field(max_length=MAX_MUTED)]


class Adjust(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    late_percent: Annotated[int, Field(ge=1, le=90)] | None = None
    allow: Topic | None = None
    block: Topic | None = None
    never: Muted | None = None


@dataclass(frozen=True)
class Notice:
    topic: str
    subject: str
    text: str
    why: str
    bot_id: UUID | None = None
    bot_name: str = HANNI_NAME
    # O que o botão principal abre: a tela Metas, Aprovações, ou o pedido para preparar as respostas.
    open: str = "goals"
    repeat: int | None = None


def prefs(conn: Connection, company_id: UUID, user_id: UUID) -> dict[str, Any]:
    row = conn.execute(
        """SELECT enabled, topics, late_percent, days, start_hour, end_hour, muted FROM notice_prefs
           WHERE company_id = %s AND user_id = %s""", (company_id, user_id)).fetchone()
    return dict(row) if row else dict(DEFAULTS)


def save(conn: Connection, company_id: UUID, user_id: UUID, data: Prefs) -> dict[str, Any]:
    values = data.model_dump()
    values["topics"] = [topic for topic in TOPICS if topic in values["topics"]]
    values["muted"] = list({normalize(item): item for item in values["muted"]}.values())
    conn.execute(
        """INSERT INTO notice_prefs (company_id, user_id, enabled, topics, late_percent, days, start_hour, end_hour, muted)
           VALUES (%(company)s, %(user)s, %(enabled)s, %(topics)s, %(late_percent)s, %(days)s, %(start_hour)s,
                   %(end_hour)s, %(muted)s)
           ON CONFLICT (user_id) DO UPDATE SET enabled = EXCLUDED.enabled, topics = EXCLUDED.topics,
               late_percent = EXCLUDED.late_percent, days = EXCLUDED.days, start_hour = EXCLUDED.start_hour,
               end_hour = EXCLUDED.end_hour, muted = EXCLUDED.muted""",
        {**values, "company": company_id, "user": user_id})
    return values


def adjust(conn: Connection, company_id: UUID, user_id: UUID, change: Adjust) -> str:
    """A pessoa pediu no chat. Devolve o que mudou, em uma frase."""
    now = prefs(conn, company_id, user_id)
    said = []
    if change.enabled is not None:
        now["enabled"] = change.enabled
        said.append("avisos ligados" if change.enabled else "avisos desligados")
    if change.late_percent is not None:
        now["late_percent"] = change.late_percent
        now["topics"] = [*now["topics"], "goal"] if "goal" not in now["topics"] else now["topics"]
        said.append(f"meta só quando passar de {change.late_percent}% de atraso")
    if change.allow and change.allow not in now["topics"]:
        now["topics"] = [*now["topics"], change.allow]
    if change.allow:
        said.append(f"pode avisar sobre {LABELS[change.allow]}")
    if change.block:
        now["topics"] = [topic for topic in now["topics"] if topic != change.block]
        said.append(f"não aviso mais sobre {LABELS[change.block]}")
    if change.never:
        now["muted"] = [*now["muted"], change.never][-MAX_MUTED:]
        said.append(f"nunca falo de {change.never}")
    if not said:
        return "Nada mudou nos avisos."
    save(conn, company_id, user_id, Prefs(**now))
    return f"Mudei nos seus avisos: {'; '.join(said)}."


# ---------------------------------------------------------------- o que vale um aviso


def about_goal(goal: dict[str, Any], now: datetime) -> Notice | None:
    where = {"bot_id": goal["bot_id"], "bot_name": goal["bot_name"] or HANNI_NAME}
    title, subject = goal["title"], f"goal:{goal['id']}"
    if goal["state"] == "ended":
        result = "sem nenhuma medição" if goal["current"] is None else f"em {goal['current_text']} de {goal['target_text']}"
        return Notice("goal", f"{subject}:end", f"O prazo da meta “{title}” terminou, {result}. Quer criar a próxima?",
                      f"o prazo era {goal['due']:%d/%m}.", **where, repeat=3650)
    if goal["state"] == "late":
        step = f"\n\nPróximo passo: {goal['next_step']}" if goal["next_step"] else ""
        return Notice(
            "goal", subject,
            f"A meta “{title}” está {goal['behind_text']} atrás do ritmo: {goal['current_text']} de "
            f"{goal['target_text']}.{step}",
            f"número de {goal['measured_at'].astimezone(ZoneInfo(TIMEZONE)):%d/%m}"
            f"{', em ' + goal['source'] if goal['source'] else ', informado por você'}.", **where)
    if goal["state"] in {"unmeasured", "on_track", "behind"}:
        since = (now.date() - (goal["measured_at"].astimezone(ZoneInfo(TIMEZONE)).date()
                               if goal["measured_at"] else goal["starts"])).days
        if since >= STALE_DAYS:
            return Notice("goal", subject, f"Estou sem número novo da meta “{title}” há {since} dias. Quanto está hoje?",
                          "sem o número, não sei se ela está no ritmo.", **where)
    return None


def candidates(conn: Connection, company_id: UUID, user_id: UUID, topics: list[str], now: datetime) -> Iterator[Notice]:
    from . import goals

    if "waiting" in topics:
        for row in conn.execute(
            """SELECT k.bot_id, k.waiting, k.checked_at, b.name FROM bot_connections k JOIN bots b ON b.id = k.bot_id
               WHERE b.company_id = %s AND b.user_id = %s AND k.app = 'whatsapp' AND k.status = 'connected'
                   AND k.waiting > 0 AND k.checked_at > clock_timestamp() - interval '3 hours'
               ORDER BY k.waiting DESC""", (company_id, user_id)).fetchall():
            count = "Uma conversa não lida" if row["waiting"] == 1 else f"{row['waiting']} conversas não lidas"
            yield Notice("waiting", f"waiting:{row['bot_id']}", f"{count} no WhatsApp. Quer que eu prepare as respostas?",
                         f"vi às {row['checked_at'].astimezone(ZoneInfo(TIMEZONE)):%Hh%M}.",
                         row["bot_id"], row["name"], "replies")
    if "goal" in topics:
        for goal in goals.listing(conn, company_id, user_id, now):
            if found := about_goal(goal, now):
                yield found
    if "approval" in topics:
        row = conn.execute(
            """SELECT count(*) AS n FROM approvals a JOIN conversations c ON c.id = a.conversation_id
               WHERE a.status = 'pending' AND c.company_id = %s AND c.user_id = %s
                   AND a.message_id > c.cleared_through_message_id
                   AND a.created_at < clock_timestamp() - interval '1 day'""", (company_id, user_id)).fetchone()
        if row and row["n"]:
            text = "Um pedido está parado esperando" if row["n"] == 1 else f"{row['n']} pedidos estão parados esperando"
            yield Notice("approval", "approval", f"{text} o seu OK.", "passou de um dia.", open="approvals")
    if "idea" in topics:
        bot = conn.execute(
            "SELECT id, name FROM bots WHERE company_id = %s AND user_id = %s ORDER BY pinned_at IS NULL, created_at LIMIT 1",
            (company_id, user_id)).fetchone()
        if bot:
            yield Notice("idea", "idea", "", "", bot["id"], bot["name"])


def quiet_about(conn: Connection, company_id: UUID, user_id: UUID, notice: Notice, now: datetime) -> bool:
    row = conn.execute(
        """SELECT sent_on, dismissed_at FROM notices WHERE company_id = %s AND user_id = %s AND subject = %s
           ORDER BY sent_on DESC LIMIT 1""", (company_id, user_id, notice.subject)).fetchone()
    if row is None:
        return False
    if (now.date() - row["sent_on"]).days < (notice.repeat or REPEAT[notice.topic]):
        return True
    # A semana do "Agora não" conta do toque: a pessoa pode responder a um aviso de dias atrás.
    said_no = row["dismissed_at"]
    return said_no is not None and (now.date() - said_no.astimezone(ZoneInfo(TIMEZONE)).date()).days < DISMISSED_DAYS


def in_window(chosen: dict[str, Any], now: datetime) -> bool:
    return now.weekday() <= LAST_WEEKDAY[chosen["days"]] and chosen["start_hour"] <= now.hour < chosen["end_hour"]


# ---------------------------------------------------------------- envio


def ask_idea(conn: Connection, conversation: UUID, notice: Notice, muted: list[str]) -> int:
    from .jobs import enqueue

    never = f" Nunca fale de: {'; '.join(muted)}." if muted else ""
    goal = ("Trazer uma ideia prática para este negócio testar nesta semana, a partir da ficha da empresa e da memória. "
            "Uma só, com o porquê e o primeiro passo, sem inventar número. Não enviar nada." + never)
    card = post(conn, conversation, "Ideia da semana", notice.bot_name, "routine", {
        "stage": "run", "status": "queued", "goal": "Ideia da semana", "schedule": "toda semana", "step": "Na fila…"})
    enqueue(conn, conversation, card, notice.bot_id, notice.bot_name, "routine", goal, payload={})
    return card


def send_to(conn: Connection, company_id: UUID, user_id: UUID, now: datetime) -> bool:
    from .api import conversation_for

    chosen = prefs(conn, company_id, user_id)
    if not chosen["enabled"] or not in_window(chosen, now):
        return False
    muted = [normalize(item) for item in chosen["muted"]]
    notice = next((item for item in candidates(conn, company_id, user_id, chosen["topics"], now)
                   if not any(word in normalize(item.text) for word in muted)
                   and not quiet_about(conn, company_id, user_id, item, now)), None)
    if notice is None:
        return False
    row = conn.execute(
        """INSERT INTO notices (company_id, user_id, sent_on, topic, subject) VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT DO NOTHING RETURNING id""",
        (company_id, user_id, now.date(), notice.topic, notice.subject)).fetchone()
    if row is None:
        return False
    conversation = conversation_for(conn, SimpleNamespace(id=user_id, company_id=company_id), notice.bot_id)
    if notice.topic == "idea":
        message = ask_idea(conn, conversation, notice, chosen["muted"])
    else:
        message = post(conn, conversation, notice.text, notice.bot_name, "text", {
            "action": "notice", "status": "open", "topic": notice.topic, "why": notice.why, "open": notice.open,
            "bot_id": str(notice.bot_id) if notice.bot_id else None})
    conn.execute("UPDATE notices SET message_id = %s WHERE id = %s", (message, row["id"]))
    return True


def send_due(conn: Connection, demo: bool = False, now: datetime | None = None) -> bool:
    """Um passo do worker: o aviso do dia de quem ainda não recebeu e tem algo que valha."""
    global last_look
    if now is None:
        if time.monotonic() - last_look < EVERY_SECONDS and last_look:
            return False
        last_look = time.monotonic()
    local = (now or datetime.now(ZoneInfo(TIMEZONE))).astimezone(ZoneInfo(TIMEZONE))
    with conn.transaction():
        people = conn.execute(
            """SELECT u.id, u.company_id FROM users u JOIN companies c ON c.id = u.company_id
               LEFT JOIN notice_prefs p ON p.user_id = u.id
               WHERE u.disabled_at IS NULL AND c.suspended_at IS NULL AND NOT company_closed(c.plan_status, c.trial_ends_at)
                   AND (NOT c.is_demo OR %(demo)s) AND coalesce(p.enabled, true)
                   AND NOT EXISTS (SELECT 1 FROM notices n WHERE n.user_id = u.id AND n.sent_on = %(today)s)
                   AND (EXISTS (SELECT 1 FROM goals g WHERE g.user_id = u.id) OR 'idea' = ANY(p.topics)
                        OR EXISTS (SELECT 1 FROM bot_connections k JOIN bots b ON b.id = k.bot_id
                                   WHERE b.user_id = u.id AND k.waiting > 0)
                        OR EXISTS (SELECT 1 FROM approvals a JOIN conversations v ON v.id = a.conversation_id
                                   WHERE v.user_id = u.id AND a.status = 'pending'))""",
            {"demo": demo, "today": local.date()}).fetchall()
    sent = False
    for person in people:
        try:
            with initiator.initiator_scope("system"), conn.transaction():
                sent = send_to(conn, person["company_id"], person["id"], local) or sent
        except Exception:  # noqa: BLE001 - o aviso de uma pessoa não derruba o das outras
            logger.exception("Falha ao montar o aviso de %s", person["id"])
    return sent


def dismiss(conn: Connection, company_id: UUID, user_id: UUID, message_id: int) -> bool:
    """ "Agora não": o mesmo assunto só volta depois de uma semana."""
    row = conn.execute(
        """UPDATE notices SET dismissed_at = coalesce(dismissed_at, clock_timestamp())
           WHERE message_id = %s AND company_id = %s AND user_id = %s RETURNING id""",
        (message_id, company_id, user_id)).fetchone()
    if row is not None:
        conn.execute("UPDATE messages SET payload = payload || %s WHERE id = %s",
                     (Jsonb({"status": "dismissed"}), message_id))
    return row is not None
