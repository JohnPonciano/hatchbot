import logging
import os

from psycopg import Error

from . import briefing, computer, connections, cost_guard, followups, heartbeat, notices, pix, platform_tools, routines, sends, shutdown
from .actions import run_routine_action
from .auth import demo_mode
from .computer import Checks
from .db import Connection, close_leftover_transaction, connect
from .leads import check_leads, check_summary
from .push import process_delivery
from .watch import poll_one, triage_one

logger = logging.getLogger(__name__)


def process_one(conn: Connection) -> bool:
    with conn.transaction():
        task = conn.execute(
            """SELECT t.id, t.company_id, t.conversation_id FROM tasks t
               JOIN users u ON u.company_id = t.company_id AND u.id = t.user_id
               JOIN companies c ON c.id = t.company_id
               WHERE t.status = 'pending' AND t.run_at <= clock_timestamp()
                 AND u.disabled_at IS NULL AND c.suspended_at IS NULL
                 AND NOT company_closed(c.plan_status, c.trial_ends_at)
                 AND (NOT c.is_demo OR %s)
               ORDER BY t.run_at, t.id LIMIT 1 FOR UPDATE OF t SKIP LOCKED""",
            (demo_mode(),),
        ).fetchone()
        if task is None:
            return False
        task_id = task["id"]

        existing = conn.execute(
            "SELECT status, error FROM executions WHERE task_id = %s", (task_id,)
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE tasks SET status = %s, error = %s WHERE id = %s",
                (existing["status"], existing["error"], task_id),
            )
            return True

        try:
            with conn.transaction():
                result_id, result = check_leads(conn, task["company_id"], task["conversation_id"])
                conn.execute(
                    """INSERT INTO executions (task_id, checked_result_id, status)
                       VALUES (%s, %s, 'completed')""",
                    (task_id, result_id),
                )
                if result.missing:
                    content = check_summary(result, "Ainda há pendências.")
                    conn.execute(
                        """INSERT INTO notifications (task_id, content) VALUES (%s, %s)
                           ON CONFLICT (task_id) DO NOTHING""",
                        (task_id, content),
                    )
        except Exception as exc:
            logger.exception("Falha ao executar tarefa %s", task_id)
            platform_tools.record_error("worker", exc, path=f"tarefa {task_id}")
            error = "A checagem de leads falhou. Consulte o log do worker."
            conn.execute(
                "INSERT INTO executions (task_id, status, error) VALUES (%s, 'failed', %s)",
                (task_id, error),
            )
            conn.execute(
                "UPDATE tasks SET status = 'failed', error = %s WHERE id = %s", (error, task_id)
            )
        else:
            conn.execute("UPDATE tasks SET status = 'completed' WHERE id = %s", (task_id,))
        return True


def process_routine(conn: Connection, checks: Checks | None = None) -> bool:
    """Roda uma rotina vencida. A rotina só consulta; ações continuam esperando aprovação.

    A conferência do computador do bot liga um navegador e demora: ela é reservada aqui (próxima
    execução já reagendada) e roda depois, fora da transação, em `checks` se houver.
    """
    can_check = checks is None or checks.free()
    busy_bots = [] if checks is None else checks.busy_bots()
    with conn.transaction():
        routine = conn.execute(
            """SELECT r.id, r.action, r.target, r.goal, r.interval_minutes, r.run_at_time,
                      to_char(r.run_at_time, 'HH24:MI') AS at,
                      r.conversation_id, c.company_id, c.user_id, c.bot_id,
                      b.name AS bot_name, b.instructions, b.focus, b.tone, b.model_tier, b.skills,
                      company.allow_external_ai
               FROM routines r JOIN conversations c ON c.id = r.conversation_id
               JOIN users u ON u.company_id = c.company_id AND u.id = c.user_id
               JOIN companies company ON company.id = c.company_id
               LEFT JOIN bots b ON b.id = c.bot_id
               WHERE r.active AND r.next_run_at <= clock_timestamp()
                 AND u.disabled_at IS NULL AND company.suspended_at IS NULL
                 AND NOT company_closed(company.plan_status, company.trial_ends_at)
                 AND (NOT company.is_demo OR %s)
                 AND (r.action <> 'check_computer'
                      OR (%s AND c.bot_id IS NOT NULL AND NOT c.bot_id = ANY(%s::uuid[])))
               ORDER BY r.next_run_at LIMIT 1 FOR UPDATE OF r SKIP LOCKED""",
            (demo_mode(), can_check, busy_bots),
        ).fetchone()
        if routine is None:
            return False
        error = None
        anchored = None
        if routine["action"] == "run_goal":
            # O bot trabalha na fila de agentes; aqui só entra o pedido da execução.
            try:
                with conn.transaction():
                    error = routines.start(conn, routine)
            except Exception as exc:
                logger.exception("Falha ao iniciar rotina %s", routine["id"])
                platform_tools.record_error(
                    "worker", exc, company_id=routine["company_id"], path="rotina run_goal"
                )
                error = "A rotina falhou. Consulte o log do worker."
            if routine["run_at_time"] is not None:
                anchored = routines.next_run(
                    routine["interval_minutes"], routine["run_at_time"], routines.now_utc(),
                    after_run=True,
                )
        elif routine["action"] != "check_computer":
            try:
                with conn.transaction():
                    run_routine_action(
                        conn,
                        routine["action"],
                        routine["company_id"],
                        routine["conversation_id"],
                        routine["bot_name"],
                    )
            except Exception as exc:
                logger.exception("Falha ao executar rotina %s", routine["id"])
                platform_tools.record_error(
                    "worker", exc, company_id=routine["company_id"],
                    path=f"rotina {routine['action']}",
                )
                error = "A rotina falhou. Consulte o log do worker."
        conn.execute(
            """UPDATE routines SET last_run_at = clock_timestamp(), last_error = %s,
                   next_run_at = coalesce(%s,
                       clock_timestamp() + interval_minutes * interval '1 minute')
               WHERE id = %s""",
            (error, anchored, routine["id"]),
        )
    if routine["action"] == "check_computer":
        if checks is None:
            computer.run(conn, routine)
        else:
            checks.submit(routine)
    return True


def check_connection(conn: Connection, checks: Checks) -> bool:
    if not checks.free():
        return False
    item = connections.due(conn, demo_mode(), checks.busy_bots())
    if item is not None:
        checks.submit(item, connections.run)
    return item is not None


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    logger.info("Worker do Dot iniciado.")
    heartbeat.start()
    checks = Checks(int(os.getenv("WORKER_COMPUTER_CHECKS", "2")))
    stop = shutdown.stop_on_sigterm()
    pix.start(stop)
    while not stop.is_set():
        try:
            with connect() as conn:
                while not stop.is_set():
                    ran_task = process_one(conn)
                    ran_routine = process_routine(conn, checks)
                    ran_push = process_delivery(conn)
                    ran_watch = poll_one(conn, demo_mode())
                    ran_triage = triage_one(conn, demo_mode())
                    ran_briefing = briefing.send_due(conn)
                    ran_notice = notices.send_due(conn, demo_mode())
                    ran_followup = followups.run_due(conn, demo_mode())
                    ran_connection = check_connection(conn, checks) or connections.alert_one(conn)
                    cost_guard.warn_owner(conn)
                    sends.sweep(conn)
                    close_leftover_transaction(conn, "worker")
                    if not (ran_task or ran_routine or ran_push or ran_watch or ran_triage
                            or ran_briefing or ran_notice or ran_connection or ran_followup):
                        stop.wait(1)
        except Error:
            logger.exception(
                "Falha de conexão ou transação no Postgres. Nova tentativa em 2 segundos."
            )
            stop.wait(2)


if __name__ == "__main__":
    main()
