"""Conexão que cai avisa uma vez, e o painel só mostra número que existe."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app import browser, connections
from tests.test_agent import new_bot
from tests.test_company import member
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark  # noqa: F401
from tests.test_inbox import decide, delegate, inbox, waiting  # noqa: F401
from tests.test_access import ask, drain, shop  # noqa: F401
from tests.test_spaces import enter, new_space, transfer

OPEN = datetime(2026, 12, 22, 10, tzinfo=ZoneInfo("America/Sao_Paulo"))
NIGHT = OPEN.replace(hour=22)


def today(browser):
    answer = browser.get("/api/dashboard/today")
    assert answer.status_code == 200, answer.text
    return answer.json()


def see(database, bot, status, **extra):  # noqa: F811
    with database() as conn:
        connections.record(conn, bot, "whatsapp", status, **extra)
        conn.commit()


def check(database, bot, **result):  # noqa: F811
    with database() as conn:
        connections.apply(conn, bot, "whatsapp", result)
        conn.commit()


def alerts(database, now=OPEN):  # noqa: F811
    with database() as conn:
        sent = 0
        while connections.alert_one(conn, now):
            sent += 1
    return sent


def kinds(database):  # noqa: F811
    with database() as conn:
        return [row["type"] for row in conn.execute("SELECT type FROM product_events ORDER BY id").fetchall()]


def test_drop_is_shown_and_alerted_only_once(database):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana, "Lia")
    check(database, bot, status="ok", unread=5, items=[{"name": "Maria"}, {"name": "João"}])
    seen = today(ana)
    assert seen["waiting_conversations"] == 2 and seen["connections"][0]["status"] == "connected"
    assert alerts(database) == 0
    check(database, bot, status="needs_login")
    check(database, bot, status="needs_login")
    [health] = ana.get("/api/connections/health").json()
    assert (health["status"], health["app"], health["bot_name"]) == ("needs_login", "whatsapp", "Lia")
    # Com a conta fora, a contagem antiga não vale mais.
    assert today(ana)["waiting_conversations"] is None
    assert alerts(database, NIGHT) == 0
    assert alerts(database) == 1 and alerts(database) == 0
    last = ana.get("/api/chat", params={"bot_id": bot}).json()[-1]
    assert "desconectou" in last["content"] and last["payload"]["push_urgent"] is True
    assert kinds(database) == ["app_connected", "connection_down"]


def test_flapping_session_waits_four_hours_for_the_next_alert(database):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana)
    see(database, bot, "connected")
    see(database, bot, "needs_login")
    assert alerts(database) == 1
    see(database, bot, "connected")
    see(database, bot, "needs_login")
    assert alerts(database) == 0
    with database() as conn:
        conn.execute("UPDATE bot_connections SET alerted_at = alerted_at - interval '4 hours 1 minute'")
        conn.commit()
    assert alerts(database) == 1
    assert kinds(database) == ["app_connected", "connection_down", "connection_up", "connection_down"]


def test_never_connected_is_not_a_drop_and_login_card_does_not_repeat(database):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana)
    see(database, bot, "needs_login")
    assert ana.get("/api/connections/health").json() == []
    see(database, bot, "connected")
    see(database, bot, "needs_login", told=True)
    assert alerts(database) == 0


def test_reading_the_qr_code_by_hand_starts_the_watch(database):  # noqa: F811
    member()
    ana, colleague = login(client()), login(client(), "colega@demo.local")
    bot = new_bot(ana)
    assert colleague.put(f"/api/connections/{bot}/whatsapp").status_code == 404
    assert ana.put(f"/api/connections/{bot}/whatsapp").status_code == 204
    check(database, bot, status="needs_login")
    seen = today(ana)
    assert seen["connections"][0]["status"] == "new" and seen["checklist"][1]["done"] is False
    # Quem ainda não entrou não "caiu".
    assert alerts(database) == 0 and kinds(database) == []
    check(database, bot, status="ok", unread=0)
    assert today(ana)["checklist"][1]["done"] is True and kinds(database) == ["app_connected"]
    # Pedir de novo não apaga o que já se sabe.
    ana.put(f"/api/connections/{bot}/whatsapp")
    assert today(ana)["connections"][0]["status"] == "connected"
    # Caiu: o passo volta a pedir, em vez de aparecer como feito.
    check(database, bot, status="needs_login")
    assert today(ana)["checklist"][1]["done"] is False


def test_whatsapp_shows_connected_only_after_the_check(database, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.browser.status", lambda bot_id: browser.BrowserStatus(
        available=True, running=True, apps=browser.app_statuses([])))
    ana = login(client())
    bot = new_bot(ana, "Lia")

    def shown():
        return {app["id"] for app in ana.get(f"/api/bots/{bot}/browser").json()["apps"] if app["connected"]}

    assert ana.put(f"/api/connections/{bot}/whatsapp").status_code == 204
    assert ana.post(f"/api/connections/{bot}/whatsapp/check").status_code == 204
    assert shown() == set()
    see(database, bot, "connected")
    assert shown() == {"whatsapp"}
    see(database, bot, "needs_login")
    assert shown() == set()


def test_slow_page_is_down_only_after_three_failures(database):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana)
    see(database, bot, "connected")
    for expected in ("connected", "connected", "down"):
        check(database, bot, status="timeout")
        assert ana.get("/api/connections/health").json()[0]["status"] == expected
    assert alerts(database) == 0
    check(database, bot, status="ok", unread=0)
    assert ana.get("/api/connections/health").json()[0]["status"] == "connected"


def test_checks_run_in_business_hours_or_when_asked(database, monkeypatch):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana)
    see(database, bot, "connected")
    path = f"/api/connections/{bot}/whatsapp"
    with database() as conn:
        assert connections.due(conn, True, [], OPEN) is None
        conn.execute("UPDATE bot_connections SET next_check_at = clock_timestamp() - interval '1 minute'")
        conn.commit()
        assert connections.due(conn, True, [], NIGHT) is None
        item = connections.due(conn, True, [], OPEN)
        assert str(item["bot_id"]) == bot and connections.due(conn, True, [], OPEN) is None
        assert ana.post(f"{path}/check").status_code == 204
        item = connections.due(conn, True, [], NIGHT)
        monkeypatch.setattr("app.browser.check", lambda bot_id, app: {"status": "needs_login"})
        connections.run(conn, item)
        assert connections.due(conn, True, [], NIGHT) is None
    assert ana.get("/api/connections/health").json()[0]["status"] == "needs_login"
    assert ana.delete(path).status_code == 204 and ana.get("/api/connections/health").json() == []


def test_another_person_cannot_see_or_touch(database):  # noqa: F811
    member()
    with client() as ana, client() as colleague:
        login(ana)
        login(colleague, "colega@demo.local")
        bot = new_bot(ana)
        see(database, bot, "connected", waiting=4)
        path = f"/api/connections/{bot}/whatsapp"
        assert today(colleague)["waiting_conversations"] is None and today(colleague)["connections"] == []
        assert colleague.post(f"{path}/check").status_code == colleague.delete(path).status_code == 404
        space = new_space(ana, "colega@demo.local")
        transfer(ana, bot, space, "move")
        # Fora do espaço, o painel não mostra o que é dele, nem conta o passo como feito.
        for person in (ana, colleague):
            seen = today(person)
            assert seen["connections"] == [] and seen["waiting_conversations"] is None
            assert seen["checklist"][1]["done"] is False
            assert enter(person, space) == 204
        # No espaço, os dois veem.
        assert today(colleague)["connections"][0]["space"] == "Atendimento"
        assert today(colleague)["checklist"][1]["done"] is True
        assert today(colleague)["waiting_conversations"] == today(ana)["waiting_conversations"] == 4


def test_numbers_match_what_was_decided_today(database, waiting):  # noqa: F811
    ana, bot, _ = waiting
    delegate(ana, bot)
    before = today(ana)
    assert (before["pending_approvals"], before["drafts_approved"], before["drafts_edited"]) == (2, 0, 0)
    draft, task = inbox(ana)["items"]
    decide(ana, draft, "edit", "Pode deixar com o vizinho")
    decide(ana, task)
    after = today(ana)
    # Passar tarefa a outro bot não é texto para cliente: não entra na conta.
    assert (after["pending_approvals"], after["drafts_approved"], after["drafts_edited"]) == (0, 1, 1)
    assert kinds(database) == ["draft_created", "draft_edited"]
    with database() as conn:
        assert "vizinho" not in str(conn.execute("SELECT payload FROM product_events").fetchall())
        conn.execute("UPDATE product_events SET created_at = created_at - interval '1 day'")
        conn.commit()
    assert today(ana)["drafts_approved"] == 0
    assert after["stale_quotes"] is after["orders_today"] is after["avg_first_response_minutes"] is None


def test_ready_team_opens_on_the_panel(database):  # noqa: F811
    with client() as ana, client() as again:
        login(ana)
        assert ana.get("/api/me").json()["has_team"] is False
        team = [item["bot"] for item in ana.get("/api/company/team").json()[:2]]
        assert ana.post("/api/company/team", json={"bots": team}).status_code == 201
        login(again)
        assert again.get("/api/me").json()["has_team"] is True
        assert [item["done"] for item in today(again)["checklist"]] == [False, False, False]


@pytest.mark.parametrize(("moment", "expected"), [
    (OPEN, True), (OPEN.replace(hour=8), True), (OPEN.replace(hour=20), False), (NIGHT, False),
    (OPEN + timedelta(days=4), True), (OPEN + timedelta(days=5), False),
])
def test_business_hours(moment, expected):
    assert connections.business_hours(moment) is expected


def test_agent_notices_the_drop(database, monkeypatch):  # noqa: F811
    from app.providers import Click, Finish, MockProvider
    from tests.test_agent import FakeBrowser

    fake = FakeBrowser()
    fake.install(monkeypatch)
    state = {"app_state": "logged_in"}
    monkeypatch.setattr("app.browser.agent_snapshot", lambda bot_id: {
        "url": "https://web.whatsapp.com/", "title": "WhatsApp", "text": "x",
        "elements": [{"index": 1, "tag": "a", "kind": "link", "label": "Conversa"}], **state})
    monkeypatch.setattr(MockProvider, "browse_step", lambda self, context: (
        Finish(do="done", summary="Li.") if state["app_state"] == "logged_in" else Click(do="click", index=1)))
    ana = login(client())
    bot = new_bot(ana)
    for expected in ("connected", "needs_login"):
        ask(ana, bot, "Veja as conversas novas", plugins=["whatsapp"], agent=True)
        drain(database)
        assert ana.get("/api/connections/health").json()[0]["status"] == expected
        state["app_state"] = "login_required"
    # O cartão de login já avisou: nada de segundo aviso.
    assert alerts(database) == 0 and inbox(ana)["items"][0]["need"] == "login"


def test_ready_cards_are_only_of_the_open_space(database):  # noqa: F811
    ana = login(client())
    mine = new_bot(ana, "Pessoal")
    for task in ("Um", "Dois", "Três", "Quatro"):
        delegate(ana, mine, task)
    spaces = {name: new_space(ana, name=name) for name in ("Vendas", "Suporte")}
    for name, space in spaces.items():
        enter(ana, space)
        delegate(ana, new_bot(ana, f"Bot {name}"), f"Tarefa de {name}")
    # Os pedidos pessoais são mais antigos e encheriam os três cartões.
    for name, space in spaces.items():
        enter(ana, space)
        found = today(ana)
        assert [item["body"] for item in found["ready"]] == [f"Tarefa de {name}"] and found["pending_approvals"] == 1
    enter(ana, None)
    found = today(ana)
    assert [item["body"] for item in found["ready"]] == ["Um", "Dois", "Três"] and found["pending_approvals"] == 4
    assert decide(ana, found["ready"][0]).status_code == 200
    assert [item["body"] for item in today(ana)["ready"]] == ["Dois", "Três", "Quatro"]
