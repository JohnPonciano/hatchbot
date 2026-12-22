"""Teste de 14 dias: começa sozinho, avisa, vira modo leitura e volta sem perder nada."""

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import browser, connections, enterprise, jobs, trial, worker, workstation
from app.api import app, websocket_owner
from tests.test_agent import new_bot
from tests.test_company import member
from tests.test_flow import PASSWORD, client, database, login  # noqa: F401
from tests.test_flow import pytestmark  # noqa: F401

AURORA = "00000000-0000-4000-8000-000000000001"
APP = Path(__file__).parents[1] / "app"


def billing(database, status="trial", days=-1.0, link=""):  # noqa: F811
    with database() as conn, conn.transaction():
        conn.execute(
            """UPDATE companies SET plan_status = %s, trial_ends_at = now() + %s * interval '1 day', payment_link = %s
               WHERE id = %s""", (status, days, link, AURORA))


def kinds(database, company):  # noqa: F811
    with database() as conn:
        return [row["type"] for row in conn.execute(
            "SELECT type FROM product_events WHERE company_id = %s ORDER BY id", (company,)).fetchall()]


def approve(database, admin, email="rosa@loja.example"):  # noqa: F811
    with database() as conn, conn.transaction():
        request = conn.execute(
            """INSERT INTO signup_requests (name, email, company, source) VALUES ('Rosa', %s, 'Loja da Rosa', 'outro')
               RETURNING id""", (email,)).fetchone()["id"]
    answer = admin.post(f"/api/platform/signups/{request}/approve", json={"company": ""})
    assert answer.status_code == 200, answer.text
    return answer.json()["company_id"]


def test_approved_company_starts_a_trial_and_existing_ones_do_not(database, monkeypatch):  # noqa: F811
    ana = login(client())
    assert ana.get("/api/me").json()["plan_status"] == "active"
    company = approve(database, ana)
    detail = ana.get(f"/api/platform/companies/{company}").json()
    left = datetime.fromisoformat(detail["trial_ends_at"]) - datetime.now(timezone.utc)
    assert detail["plan_status"] == "trial" and timedelta(days=13, hours=23) < left <= timedelta(days=14)
    # Limites do plano maior, sem aumentar a franquia de créditos.
    assert detail["plan_limits"]["bots"] == enterprise.PLANS["profissional"]["bots"]
    assert detail["plan_limits"]["monthly_credits"] == detail["monthly_credits"]
    assert kinds(database, company) == ["trial_started"]
    monkeypatch.setenv("TRIAL_DAYS", "0")
    other = approve(database, ana, "bia@loja.example")
    assert ana.get(f"/api/platform/companies/{other}").json()["plan_status"] == "active"


def test_login_answers_the_same_person_as_me(database):  # noqa: F811
    """O app abre com a resposta do login: faltar um campo ali esconde a faixa até recarregar."""
    billing(database, days=2, link="https://pagar.example/loja")
    ana = client()
    entered = ana.post("/api/login", json={"email": "ana@demo.local", "password": PASSWORD})
    assert entered.status_code == 200 and entered.json()["plan_status"] == "trial"
    assert entered.json() == ana.get("/api/me").json()


def test_ended_trial_is_read_only_and_keeps_everything(database, monkeypatch):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana)
    billing(database, days=2)
    assert ana.get("/api/me").json()["closed"] is False
    assert ana.post("/api/chat", json={"content": "oi", "bot_id": bot}).status_code == 204
    billing(database)
    me = ana.get("/api/me").json()
    assert me["closed"] is True and me["plan_status"] == "trial"
    # Lê tudo, não muda nada.
    assert [item["id"] for item in ana.get("/api/bots").json()] == [bot]
    assert len(ana.get(f"/api/chat?bot_id={bot}").json()) >= 2
    for path, body in [
        ("/api/chat", {"content": "oi", "bot_id": bot}), ("/api/bots", {}), (f"/api/bots/{bot}", {}),
        ("/api/company/first-reply", {}), ("/api/approvals/inbox/x/decision", {}), ("/api/routines", {}),
    ]:
        refused = ana.post(path, json=body)
        assert (refused.status_code, refused.json()["detail"]) == (402, trial.CLOSED), path
    # A conta da pessoa, a leitura e a retirada de dados continuam.
    assert ana.post("/api/chat/read", json={"bot_id": bot}).status_code == 204
    assert ana.request("DELETE", "/api/memories").status_code == 204
    assert ana.post("/api/chat/clear", json={"bot_id": bot}).status_code == 200
    monkeypatch.setattr(browser, "reset", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(workstation, "reset", lambda *_args, **_kwargs: None)
    assert ana.post(f"/api/bots/{bot}/delete").status_code == 204
    assert ana.get("/api/bots").json() == []
    assert ana.post("/api/logout").status_code == 204
    # Outra empresa não é afetada.
    bruno = login(client(), "bruno@demo.local")
    assert bruno.post("/api/chat", json={"content": "oi"}).status_code == 204


def test_live_browser_and_background_work_stop(database, monkeypatch):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana)
    token = ana.cookies["dot_session"]
    with database() as conn, conn.transaction():
        chat = conn.execute(
            """INSERT INTO conversations (company_id, user_id, bot_id)
               SELECT company_id, user_id, id FROM bots WHERE id = %s
               ON CONFLICT DO NOTHING RETURNING id""", (bot,)).fetchone()
        chat = chat or conn.execute("SELECT id FROM conversations WHERE bot_id = %s", (bot,)).fetchone()
        conn.execute(
            """INSERT INTO routines (conversation_id, action, goal, interval_minutes, next_run_at)
               VALUES (%s, 'run_goal', 'Resumo do dia', 60, now() - interval '1 minute')""", (chat["id"],))
        connections.record(conn, bot, "whatsapp", "connected")
        conn.execute("UPDATE bot_connections SET next_check_at = now() - interval '1 minute', asked = true")
    assert websocket_owner(token, "http://app", "app", bot)
    billing(database)
    assert not websocket_owner(token, "http://app", "app", bot)
    with database() as conn:
        assert worker.process_routine(conn) is False
        assert connections.due(conn, True, []) is None
    billing(database, "active")
    with database() as conn:
        assert worker.process_routine(conn) is True
    # Um trabalho que já estava na fila quando o teste acabou termina com o motivo.
    billing(database)
    with database() as conn:
        while jobs.process_one(conn):
            pass
        last = conn.execute("SELECT content, payload FROM messages ORDER BY id DESC LIMIT 1").fetchone()
        assert trial.CLOSED in f"{last['content']} {last['payload']}"


def test_platform_changes_billing_and_measures_the_conversion(database):  # noqa: F811
    ana, bruno = login(client()), login(client(), "bruno@demo.local")
    company = approve(database, ana)
    url = f"/api/platform/companies/{company}/billing"
    assert bruno.post(url, json={"status": "active"}).status_code == 403
    end = "2030-01-10T23:59:59+00:00"
    pix = "00020126580014br.gov.bcb.pix0136chave-de-exemplo5204000053039865802BR"
    assert ana.post(url, json={"status": "trial", "trial_ends_at": end, "payment_link": pix}).status_code == 204
    detail = ana.get(f"/api/platform/companies/{company}").json()
    assert detail["payment_link"] == pix and detail["trial_ends_at"].startswith("2030-01-10")
    for link in ["javascript:alert(1)", "http://sem-seguranca.example", "https://a b"]:
        assert ana.post(url, json={"status": "active", "payment_link": link}).status_code == 422, link
    for status in ["active", "past_due", "active"]:
        assert ana.post(url, json={"status": status}).status_code == 204
    # Pagou uma vez, converteu uma vez.
    assert kinds(database, company) == ["trial_started", "trial_converted"]
    assert ana.post(f"/api/platform/companies/{AURORA}/billing", json={"status": "cancelled"}).status_code == 409
    assert ana.post(url.replace(company, "00000000-0000-4000-8000-00000000dead"), json={"status": "active"}).status_code == 404


def test_late_payment_only_warns_and_only_admins_see_the_link(database):  # noqa: F811
    member()
    billing(database, "past_due", link="https://pagar.example/loja")
    ana, colleague = login(client()), login(client(), "colega@demo.local")
    assert ana.get("/api/me").json()["payment_link"] == "https://pagar.example/loja"
    seen = colleague.get("/api/me").json()
    assert seen["payment_link"] == "" and seen["closed"] is False
    assert ana.post("/api/chat", json={"content": "oi"}).status_code == 204


def test_every_route_that_removes_something_works_in_read_only_mode():
    """Rota nova de apagar por POST não pode prender o dado de quem parou de pagar."""
    verbs = ("delete", "unpublish", "cancel", "clear", "revoke", "reset", "unsubscribe")
    paths = [route.path for route in app.routes if "POST" in (getattr(route, "methods", None) or ())
             and route.path.rsplit("/", 1)[-1] in verbs]
    assert "/api/bots/{bot_id}/delete" in paths
    assert [path for path in paths if not trial.ALWAYS.match(path)] == []


@pytest.mark.parametrize("name", ["worker.py", "connections.py", "watch.py", "briefing.py"])
def test_background_queries_that_skip_suspended_also_skip_closed(name):
    """Consulta nova em segundo plano não pode esquecer o modo leitura."""
    text = (APP / name).read_text()
    skips = len(re.findall(r"suspended_at IS NULL", text))
    assert skips and skips == len(re.findall(r"NOT company_closed\(", text))
