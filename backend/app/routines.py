"""Rotinas do bot: um objetivo livre que o worker repete sozinho no horário combinado.

Fluxo:
1. No chat, a pessoa pede "me manda as notícias de IA todo dia às 8h". O bot responde com a ação
   routine e o servidor mostra um card de proposta; nada roda antes da confirmação.
2. Confirmada (no card ou criada direto em Tarefas), a rotina entra na tabela routines com
   action = 'run_goal'.
3. Na hora, o worker posta um card da execução na conversa do bot e põe um trabalho 'routine' na
   fila de agentes. O bot faz o trabalho (pesquisa, navegador) e responde na conversa dele.
"""

from datetime import datetime, time, timedelta, timezone
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from .actions import post
from .db import Connection
from .providers import RoutineRequest
from .usage import TIMEZONE

# Rotinas com objetivo gastam IA a cada execução: não rodam mais que isso.
MIN_INTERVAL = 15
MAX_INTERVAL = 10080
MAX_PER_BOT = 10

ROUTINE_COLUMNS = """r.id, r.action, r.target, r.goal, r.interval_minutes,
    to_char(r.run_at_time, 'HH24:MI') AS at, r.next_run_at, r.last_run_at, r.last_error, r.active,
    c.bot_id, b.name AS bot_name"""


class RoutineError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def every(minutes: int) -> str:
    if minutes % 1440 == 0:
        days = minutes // 1440
        if days == 7:
            return "toda semana"
        return "todo dia" if days == 1 else f"a cada {days} dias"
    if minutes % 60 == 0:
        hours = minutes // 60
        return "a cada hora" if hours == 1 else f"a cada {hours} horas"
    return "a cada minuto" if minutes == 1 else f"a cada {minutes} minutos"


def schedule_label(minutes: int, at: str | None) -> str:
    return f"{every(minutes)} às {at}" if at else every(minutes)


def normalize(minutes: int, at: str | None) -> tuple[int, str | None]:
    """Intervalo dentro dos limites; horário só vale para intervalos de dias inteiros."""
    minutes = min(max(minutes, MIN_INTERVAL), MAX_INTERVAL)
    if at:
        minutes = max(1, round(minutes / 1440)) * 1440
    return minutes, at or None


def parse_at(at: str | None) -> time | None:
    if not at:
        return None
    hours, minutes = at.split(":")
    return time(int(hours), int(minutes))


def next_run(minutes: int, at: str | time | None, now: datetime, after_run: bool = False) -> datetime:
    """Próxima execução. Com horário, a próxima vez que o relógio local marcar `at`."""
    clock = parse_at(at) if isinstance(at, str) else at
    if clock is None:
        return now + timedelta(minutes=minutes)
    zone = ZoneInfo(TIMEZONE)
    local = now.astimezone(zone)
    candidate = datetime.combine(local.date(), clock, zone)
    if candidate <= local:
        candidate += timedelta(days=1)
    if after_run:
        # A cada N dias: a execução de hoje já foi, a próxima é daqui a N dias.
        candidate += timedelta(days=minutes // 1440 - 1)
    return candidate.astimezone(timezone.utc)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- proposta no chat


def proposal(decision: RoutineRequest, has_bot: bool) -> tuple[str, str, dict[str, Any] | None]:
    """Texto, tipo e payload da resposta do bot a um pedido de rotina."""
    if not has_bot:
        return (
            "Quem faz trabalhos sozinho no horário combinado são os bots da equipe. Chame um bot "
            "com @Nome e peça para ele, ou crie uma rotina na tela Tarefas.",
            "text",
            None,
        )
    minutes, at = normalize(decision.interval_minutes, decision.at)
    label = schedule_label(minutes, at)
    payload = {
        "stage": "proposal",
        "status": "proposed",
        "goal": decision.goal,
        "interval_minutes": minutes,
        "at": at,
        "schedule": label,
    }
    content = (
        f"Posso fazer isso sozinho {label}, mesmo com o app fechado, e te mandar o resultado "
        "aqui na conversa. Confirme para eu começar."
    )
    return content, "routine", payload


def create(
    conn: Connection, conversation_id: UUID, goal: str, minutes: int, at: str | None
) -> UUID:
    goal = " ".join(goal.split())
    if not goal:
        raise RoutineError(422, "Diga o que o bot deve fazer em cada execução.")
    minutes, at = normalize(minutes, at)
    count = conn.execute(
        """SELECT count(*) AS n FROM routines
           WHERE conversation_id = %s AND action = 'run_goal' AND active""",
        (conversation_id,),
    ).fetchone()
    assert count is not None
    if count["n"] >= MAX_PER_BOT:
        raise RoutineError(409, f"Cada bot tem até {MAX_PER_BOT} rotinas ativas. Pause uma para criar outra.")
    row = conn.execute(
        """INSERT INTO routines (conversation_id, action, goal, interval_minutes, run_at_time,
                                 next_run_at)
           VALUES (%s, 'run_goal', %s, %s, %s, %s) RETURNING id""",
        (conversation_id, goal[:1000], minutes, parse_at(at), next_run(minutes, at, now_utc())),
    ).fetchone()
    assert row is not None
    return row["id"]


def created_text(goal: str, minutes: int, at: str | None) -> str:
    return (
        f"Rotina criada: {schedule_label(*normalize(minutes, at))} eu faço “{goal}” e te mando o "
        "resultado aqui. Você pausa, roda agora ou apaga em Tarefas."
    )


def routine_row(conn: Connection, routine_id: UUID) -> dict:
    row = conn.execute(
        f"""SELECT {ROUTINE_COLUMNS} FROM routines r
            JOIN conversations c ON c.id = r.conversation_id LEFT JOIN bots b ON b.id = c.bot_id
            WHERE r.id = %s""",
        (routine_id,),
    ).fetchone()
    assert row is not None
    return row


def confirm(conn: Connection, company_id: UUID, user_id: UUID, message_id: int) -> dict:
    message = conn.execute(
        """SELECT m.id, m.payload, m.conversation_id, m.bot_name, c.bot_id FROM messages m
           JOIN conversations c ON c.id = m.conversation_id
           WHERE m.id = %s AND m.kind = 'routine' AND c.company_id = %s AND c.user_id = %s
               AND m.id > c.cleared_through_message_id
           FOR UPDATE OF m""",
        (message_id, company_id, user_id),
    ).fetchone()
    if message is None or (message["payload"] or {}).get("stage") != "proposal":
        raise RoutineError(404, "Proposta de rotina não encontrada.")
    payload = message["payload"]
    if payload.get("status") == "active" and payload.get("routine_id"):
        return routine_row(conn, UUID(payload["routine_id"]))
    if payload.get("status") != "proposed":
        raise RoutineError(409, "Essa proposta foi cancelada. Peça de novo no chat.")
    if message["bot_id"] is None:
        raise RoutineError(422, "Só bots da equipe fazem rotinas.")
    routine_id = create(
        conn, message["conversation_id"], payload["goal"], payload["interval_minutes"], payload.get("at")
    )
    conn.execute(
        """UPDATE messages SET payload = payload || jsonb_build_object(
               'status', 'active', 'routine_id', %s::text) WHERE id = %s""",
        (routine_id, message_id),
    )
    post(conn, message["conversation_id"],
         created_text(payload["goal"], payload["interval_minutes"], payload.get("at")),
         message["bot_name"])
    return routine_row(conn, routine_id)


def cancel(conn: Connection, company_id: UUID, user_id: UUID, message_id: int) -> None:
    updated = conn.execute(
        """UPDATE messages m SET payload = m.payload || '{"status": "cancelled"}'::jsonb
           FROM conversations c
           WHERE c.id = m.conversation_id AND m.id = %s AND m.kind = 'routine'
               AND c.company_id = %s AND c.user_id = %s AND m.payload->>'stage' = 'proposal'
               AND m.payload->>'status' = 'proposed'
           RETURNING m.id""",
        (message_id, company_id, user_id),
    ).fetchone()
    if updated is None:
        raise RoutineError(404, "Proposta de rotina não encontrada.")


# ---------------------------------------------------------------- execução


def start(conn: Connection, routine: dict) -> str | None:
    """Põe uma execução da rotina na fila do bot. Devolve um erro para guardar na rotina."""
    from .jobs import enqueue

    if routine["bot_id"] is None:
        return "Só bots da equipe fazem rotinas."
    running = conn.execute(
        """SELECT 1 FROM agent_jobs WHERE kind = 'routine' AND state <> 'finished'
               AND payload->>'routine_id' = %s LIMIT 1""",
        (str(routine["id"]),),
    ).fetchone()
    if running:
        return "Pulei uma execução: a anterior ainda não tinha terminado."
    goal = routine["goal"]
    payload = {
        "stage": "run",
        "status": "queued",
        "routine_id": str(routine["id"]),
        "goal": goal,
        "schedule": schedule_label(routine["interval_minutes"], routine.get("at")),
        "step": "Na fila…",
    }
    card_id = post(conn, routine["conversation_id"], f"Rotina: {goal}", routine["bot_name"],
                   "routine", payload)
    enqueue(conn, routine["conversation_id"], card_id, routine["bot_id"], routine["bot_name"],
            "routine", goal, payload={"routine_id": str(routine["id"])})
    return None


def run_message(goal: str) -> str:
    local = now_utc().astimezone(ZoneInfo(TIMEZONE))
    return f"{goal}\n\n(Rotina rodando sozinha em {local:%d/%m/%Y %H:%M}.)"

