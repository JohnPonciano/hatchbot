"""Avisos proativos: um por dia, no horário, com motivo, sem repetir e só do que a pessoa deixou."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app import goals, notices
from tests.test_events import chat, make_bot
from tests.test_flow import client, database, login, pytestmark  # noqa: F401

ZONE = ZoneInfo("America/Sao_Paulo")


def workday(hour=10, plus=0):
    """Uma terça-feira que ainda vem: perto de hoje e longe do domingo."""
    now = datetime.now(ZONE)
    return (now + timedelta(days=(1 - now.weekday()) % 7 + 7 + plus)).replace(hour=hour, minute=0)


def late_goal(database, title="Vendas"):  # noqa: F811
    """Meta que passou de um terço do prazo com 10% feito. A medição é da véspera do aviso: contada de
    hoje, passaria de uma semana conforme o dia em que o teste roda, e sairia o aviso de número parado."""
    with database() as conn:
        user = conn.execute("SELECT id, company_id FROM users WHERE email = 'ana@demo.local'").fetchone()
        day = goals.today()
        conn.execute(
            """INSERT INTO goals (company_id, user_id, title, unit, target, current_value, measured_at, starts_on, due_on)
               VALUES (%s, %s, %s, 'R$', 1000, 100, %s, %s, %s)""",
            (user["company_id"], user["id"], title, workday(plus=-1), day - timedelta(days=20), day + timedelta(days=40)))
    return user["company_id"], user["id"]


def send(database, now, demo=True):  # noqa: F811
    with database() as conn:
        return notices.send_due(conn, demo, now)


def posted(browser):
    return [m for m in browser.get("/api/chat").json() if (m["payload"] or {}).get("action") == "notice"]


def test_one_notice_a_day_inside_the_window_and_with_a_reason(database):  # noqa: F811
    late_goal(database)
    with client() as browser:
        login(browser)
        assert not send(database, workday(8)) and not send(database, workday(18))
        assert not send(database, workday(plus=5)), "domingo não é dia de aviso"
        assert not send(database, workday(), demo=False), "empresa de demonstração em produção não recebe"
        assert send(database, workday())
        notice, = posted(browser)
        assert "atrás do ritmo" in notice["content"] and notice["payload"]["why"]
        late_goal(database, "Outra meta")
        assert not send(database, workday(11)), "saíram dois avisos no mesmo dia"
        assert send(database, workday(plus=1)), "a outra meta fica para o dia seguinte"
        assert not send(database, workday(plus=2)), "repetiu o mesmo assunto na mesma semana"


def test_preferences_silence_topics_and_words(database):  # noqa: F811
    owner = late_goal(database)
    with client() as browser:
        login(browser)
        prefs = browser.get("/api/notices/prefs").json()
        assert prefs["enabled"] and "idea" not in prefs["topics"]
        for change in ({"enabled": False}, {"topics": []}, {"muted": ["vendas"]}, {"late_percent": 90}):
            assert browser.put("/api/notices/prefs", json={**prefs, **change}).status_code == 200
            assert not send(database, workday()), change
        assert browser.put("/api/notices/prefs", json={**prefs, "end_hour": 9}).status_code == 422
        assert browser.put("/api/notices/prefs", json={**prefs, "topics": ["spam"]}).status_code == 422
        with database() as conn:
            said = notices.adjust(conn, *owner, notices.Adjust(late_percent=10, block="waiting", never="concorrentes"))
        assert "10%" in said
        seen = browser.get("/api/notices/prefs").json()
        assert seen["late_percent"] == 10 and "waiting" not in seen["topics"] and "concorrentes" in seen["muted"]


def test_not_now_holds_the_subject_and_belongs_to_the_owner(database):  # noqa: F811
    late_goal(database)
    with client() as browser, client() as other:
        login(browser)
        login(other, "bruno@demo.local")
        assert send(database, workday())
        notice = posted(browser)[0]["id"]
        assert other.post(f"/api/notices/{notice}/dismiss").status_code == 404
        assert browser.post(f"/api/notices/{notice}/dismiss").status_code == 204
        assert posted(browser)[0]["payload"]["status"] == "dismissed"
        assert posted(other) == []


def test_waiting_customers_and_weekly_idea(database):  # noqa: F811
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Bia")
        with database() as conn:
            conn.execute(
                """INSERT INTO bot_connections (bot_id, app, status, waiting, checked_at, next_check_at)
                   VALUES (%s, 'whatsapp', 'connected', 3, clock_timestamp(), clock_timestamp())""", (bot_id,))
        assert send(database, workday())
        notice = chat(browser, bot_id)[-1]
        assert notice["content"].startswith("3 conversas não lidas") and notice["payload"]["open"] == "replies"

        prefs = browser.get("/api/notices/prefs").json()
        browser.put("/api/notices/prefs", json={**prefs, "topics": ["idea"], "muted": ["concorrentes"]})
        assert send(database, workday(plus=1))
        with database() as conn:
            job = conn.execute("SELECT goal FROM agent_jobs WHERE kind = 'routine'").fetchone()
        assert "Nunca fale de: concorrentes" in job["goal"] and "Não enviar nada" in job["goal"]
        assert not send(database, workday(plus=2)), "a ideia é uma por semana"


def test_not_now_counts_a_week_from_the_tap(database):  # noqa: F811
    from app import notices as module

    company_id, user_id = late_goal(database)
    now = workday()
    with database() as conn:
        conn.execute(
            """INSERT INTO notices (company_id, user_id, sent_on, topic, subject, dismissed_at)
               VALUES (%s, %s, %s, 'waiting', 'waiting:x', %s)""",
            (company_id, user_id, (now - timedelta(days=8)).date(), now - timedelta(days=1)))
        notice = module.Notice("waiting", "waiting:x", "", "")
        assert module.quiet_about(conn, company_id, user_id, notice, now)
        assert not module.quiet_about(conn, company_id, user_id, notice, now + timedelta(days=6))
