"""Parar a navegação conclui job/cartão mesmo quando o agente morreu no serviço."""

from psycopg.types.json import Jsonb

from app import jobs
from tests.test_flow import database  # noqa: F401
from tests.test_flow import pytestmark as needs_database

pytestmark = needs_database


def test_stop_bot_browse_concludes_orphaned_card(database):  # noqa: F811
    with database() as conn:
        ana = conn.execute(
            "SELECT id, company_id FROM users WHERE email = 'ana@demo.local'").fetchone()
        bot_id = conn.execute(
            """INSERT INTO bots (company_id, user_id, name, instructions, focus)
               VALUES (%s, %s, 'Navegador', 'x', 'research') RETURNING id""",
            (ana["company_id"], ana["id"]),
        ).fetchone()["id"]
        conversation_id = conn.execute(
            """INSERT INTO conversations (company_id, user_id, bot_id)
               VALUES (%s, %s, %s) RETURNING id""",
            (ana["company_id"], ana["id"], bot_id),
        ).fetchone()["id"]
        card_id = conn.execute(
            """INSERT INTO messages (conversation_id, role, content, bot_name, kind, payload)
               VALUES (%s, 'assistant', 'Vou usar meu navegador', 'Navegador', 'browse', %s)
               RETURNING id""",
            (conversation_id, Jsonb({"status": "running", "step": "Pensando…"})),
        ).fetchone()["id"]
        job_id = conn.execute(
            """INSERT INTO agent_jobs (conversation_id, card_id, bot_id, bot_name, kind, goal, state)
               VALUES (%s, %s, %s, 'Navegador', 'browse', 'Ler o site', 'running') RETURNING id""",
            (conversation_id, card_id, bot_id),
        ).fetchone()["id"]

        with conn.transaction():
            stopped = jobs.stop_bot_browse(conn, bot_id)
        assert stopped == 1

        job = conn.execute("SELECT state FROM agent_jobs WHERE id = %s", (job_id,)).fetchone()
        assert job["state"] == "finished"
        card = conn.execute(
            "SELECT payload FROM messages WHERE id = %s", (card_id,)).fetchone()
        assert card["payload"]["status"] == "error"
        follow_up = conn.execute(
            """SELECT content FROM messages WHERE conversation_id = %s AND role = 'assistant'
               AND content LIKE 'Parado pela pessoa%%'""",
            (conversation_id,),
        ).fetchall()
        assert follow_up

        # Parar de novo não faz nada (nada aberto).
        with conn.transaction():
            assert jobs.stop_bot_browse(conn, bot_id) == 0
