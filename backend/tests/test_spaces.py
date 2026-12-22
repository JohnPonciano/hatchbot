"""Espaços de trabalho: quem entra, o que cada um alcança e o que vai junto com o bot."""

from datetime import datetime

from app import briefing, credits, spaces
from app.db import connect
from tests.test_company import member
from tests.test_flow import CHECK, SCHEDULE, client, confirm, login, pytestmark  # noqa: F401


def person(email):
    with connect() as conn:
        return str(conn.execute("SELECT id FROM users WHERE email = %s", (email,)).fetchone()["id"])


def new_bot(browser, name="Lia"):
    answer = browser.post("/api/bots", json={
        "name": name, "instructions": "Responde clientes.", "focus": "messages"})
    assert answer.status_code == 201, answer.text
    return answer.json()["id"]


def new_space(browser, *emails, name="Atendimento"):
    answer = browser.post("/api/spaces", json={"name": name, "members": [person(email) for email in emails]})
    assert answer.status_code == 201, answer.text
    return answer.json()["id"]


def enter(browser, space_id):
    return browser.post("/api/spaces/open", json={"space_id": space_id}).status_code


def names(browser):
    return [bot["name"] for bot in browser.get("/api/bots").json()]


def transfer(browser, bot_id, space_id, mode):
    return browser.post("/api/spaces/transfer", json={"bot_id": bot_id, "space_id": space_id, "mode": mode})


def test_everyone_in_the_space_works_in_the_same_chat(database):
    member()
    with client() as ana, client() as colleague:
        login(ana)
        login(colleague, "colega@demo.local")
        bot = new_bot(ana)
        space = new_space(ana, "colega@demo.local")
        copied = transfer(ana, bot, space, "copy").json()["id"]
        assert "Lia" in names(ana) and "Lia" not in names(colleague)
        assert enter(ana, space) == enter(colleague, space) == 204
        assert names(ana) == names(colleague) == ["Lia"]
        me = colleague.get("/api/me").json()
        assert (me["name"], me["space"]["name"], me["space"]["can_manage"]) == ("Colega", "Atendimento", False)
        assert colleague.post("/api/chat", json={"content": "Oi, tudo bem?", "bot_id": copied}).status_code in (202, 204)
        first = ana.get(f"/api/chat?bot_id={copied}").json()[0]
        assert (first["content"], first["payload"]["author"]) == ("Oi, tudo bem?", "Colega")
        assert enter(colleague, None) == 204
        assert names(colleague) == []


def test_outsiders_never_reach_a_space(database):
    member()
    with client() as ana, client() as colleague, client() as bruno:
        login(ana)
        login(colleague, "colega@demo.local")
        login(bruno, "bruno@demo.local")
        bot, space = new_bot(ana), new_space(ana)
        for stranger in (colleague, bruno):
            assert enter(stranger, space) == 404
            assert stranger.get("/api/spaces").json()["spaces"] == []
            assert transfer(stranger, bot, None, "copy").status_code == 404
            assert stranger.post(f"/api/spaces/{space}", json={"name": "Meu"}).status_code == 404
            assert stranger.post(f"/api/spaces/{space}/delete").status_code == 404
        # Pessoa de outra empresa não vira membro.
        invited = {"name": "Atendimento", "members": [person("bruno@demo.local")]}
        assert ana.post(f"/api/spaces/{space}", json=invited).status_code == 422


def test_removed_member_loses_access_at_once(database):
    member()
    with client() as ana, client() as colleague:
        login(ana)
        login(colleague, "colega@demo.local")
        space = new_space(ana, "colega@demo.local")
        assert transfer(ana, new_bot(ana), space, "move").status_code == 200
        assert enter(colleague, space) == 204 and names(colleague) == ["Lia"]
        keep = {"name": "Atendimento", "members": [person("ana@demo.local")]}
        assert ana.post(f"/api/spaces/{space}", json=keep).status_code == 204
        assert names(colleague) == [] and colleague.get("/api/me").json()["space"] is None


def test_move_takes_work_and_leaves_personal_access_behind(database):
    with client() as ana:
        login(ana)
        bot, space = new_bot(ana), new_space(ana)
        assert ana.post("/api/chat", json={"content": "Oi, tudo bem?", "bot_id": bot}).status_code in (202, 204)
        assert ana.post(f"/api/bots/{bot}/autonomy", json={"level": "full"}).status_code == 200
        with connect() as conn:
            conn.execute(
                """INSERT INTO approval_rules (company_id, user_id, bot_id, scope, server_key, server_label, tool)
                   SELECT company_id, user_id, id, 'bot', 'x', 'X', 'enviar' FROM bots WHERE id = %s""", (bot,))
        assert transfer(ana, bot, space, "move").json()["id"] == bot
        assert "Lia" not in names(ana)
        assert enter(ana, space) == 204
        moved = ana.get("/api/bots").json()[0]
        assert (moved["id"], moved["autonomy"]) == (bot, "ask")
        assert ana.get(f"/api/chat?bot_id={bot}").json()[0]["content"] == "Oi, tudo bem?"
        with connect() as conn:
            assert conn.execute("SELECT 1 FROM approval_rules WHERE bot_id = %s", (bot,)).fetchone() is None
        # E volta para a pessoa com o mesmo histórico.
        assert transfer(ana, bot, None, "move").status_code == 200
        assert names(ana) == []
        enter(ana, None)
        assert ana.get(f"/api/chat?bot_id={bot}").json()[0]["content"] == "Oi, tudo bem?"


def test_move_waits_for_running_work(database):
    with client() as ana:
        login(ana)
        bot, space = new_bot(ana), new_space(ana)
        ana.post("/api/chat", json={"content": "Oi", "bot_id": bot})
        with connect() as conn:
            conn.execute("UPDATE conversations SET busy_since = clock_timestamp() WHERE bot_id = %s", (bot,))
        assert transfer(ana, bot, space, "move").status_code == 409
        assert "Lia" in names(ana)


def test_scheduled_tasks_follow_the_moved_bot(database):
    with client() as ana:
        login(ana)
        bot, space = new_bot(ana), new_space(ana)
        for text in (CHECK, SCHEDULE):
            ana.post("/api/chat", json={"content": text, "bot_id": bot})
        history = ana.get(f"/api/chat?bot_id={bot}").json()
        confirm(ana, next(row["proposal_id"] for row in history if row["proposal_id"]))
        assert len(ana.get("/api/tasks").json()) == 1
        assert transfer(ana, bot, space, "move").status_code == 200
        assert ana.get("/api/tasks").json() == []
        enter(ana, space)
        assert len(ana.get("/api/tasks").json()) == 1


def test_copy_is_a_clean_bot_and_repeated_names_get_a_number(database):
    with client() as ana:
        login(ana)
        bot, space = new_bot(ana), new_space(ana)
        ana.post("/api/chat", json={"content": "Segredo", "bot_id": bot})
        copies = [transfer(ana, bot, space, "copy").json()["id"] for _ in range(2)]
        enter(ana, space)
        assert sorted(names(ana)) == ["Lia", "Lia 2"]
        assert all(ana.get(f"/api/chat?bot_id={item}").json() == [] for item in copies)


def test_only_who_manages_changes_what_affects_everyone(database):
    member()
    with client() as ana, client() as colleague:
        login(ana)
        login(colleague, "colega@demo.local")
        space = new_space(ana, "colega@demo.local")
        bot = transfer(ana, new_bot(ana), space, "move").json()["id"]
        enter(colleague, space)
        assert colleague.post(f"/api/bots/{bot}/delete").status_code == 403
        assert colleague.post(f"/api/bots/{bot}/autonomy", json={"level": "full"}).status_code == 403
        assert colleague.delete(f"/api/bots/{bot}/machine").status_code == 403
        assert colleague.post(f"/api/bots/{bot}/browser/reset").status_code == 403
        assert transfer(colleague, bot, None, "move").status_code == 403
        assert colleague.post(f"/api/spaces/{space}", json={"name": "Meu"}).status_code == 403
        assert transfer(colleague, bot, None, "copy").status_code == 200
        assert names(colleague) == ["Lia"]
        # Espaço com bot não some por engano.
        assert ana.post(f"/api/spaces/{space}/delete").status_code == 409
        assert transfer(ana, bot, None, "move").status_code == 200
        assert ana.post(f"/api/spaces/{space}/delete").status_code == 204
        assert colleague.get("/api/me").json()["space"] is None


def test_other_tab_cannot_act_in_the_wrong_space(database):
    with client() as ana:
        login(ana)
        space = new_space(ana)
        assert ana.get("/api/bots", headers={"X-Dot-Space": ""}).status_code == 200
        enter(ana, space)
        assert ana.get("/api/bots", headers={"X-Dot-Space": ""}).status_code == 409
        assert ana.get("/api/bots", headers={"X-Dot-Space": space}).status_code == 200
        assert ana.get("/api/me", headers={"X-Dot-Space": ""}).status_code == 200


def test_account_routes_stay_with_the_person(database):
    with client() as ana:
        login(ana)
        enter(ana, new_space(ana))
        assert ana.post("/api/me/profile", json={"name": "Ana Lima"}).status_code == 200
        me = ana.get("/api/me").json()
        assert (me["name"], me["space"]["name"]) == ("Ana Lima", "Atendimento")
        with connect() as conn:
            assert conn.execute("SELECT name FROM users WHERE is_space").fetchone()["name"] == "Atendimento"


def test_space_owner_is_not_a_person(database, monkeypatch):
    with client() as ana:
        login(ana)
        before = ana.get("/api/workspace").json()
        new_space(ana, name="Vendas")
        after = ana.get("/api/workspace").json()
        assert after["usage"]["users"] == before["usage"]["users"]
        assert [item["id"] for item in after["members"]] == [item["id"] for item in before["members"]]
        with connect() as conn:
            owner = conn.execute("SELECT id, email, company_id FROM users WHERE is_space").fetchone()
            assert credits.snapshot(conn, owner["company_id"], owner["id"]).users == before["usage"]["users"]
        assert ana.post("/api/login", json={"email": owner["email"], "password": "demo1234"}).status_code in (401, 422)
        with connect() as conn:
            briefing.send_due(conn, now=datetime(2030, 1, 7, 12, tzinfo=briefing.TIMEZONE))
            assert conn.execute("SELECT 1 FROM conversations WHERE user_id = %s", (owner["id"],)).fetchone() is None


def test_alerts_reach_members_but_replies_do_not(database):
    member()
    with client() as ana:
        login(ana)
        space = new_space(ana, "colega@demo.local")
        bot = transfer(ana, new_bot(ana), space, "move").json()["id"]
        enter(ana, space)
        ana.post("/api/chat", json={"content": "Oi", "bot_id": bot})
    with connect() as conn:
        for email in ("ana@demo.local", "colega@demo.local", "bruno@demo.local"):
            conn.execute("""INSERT INTO push_subscriptions (endpoint, user_id, public_key, p256dh, auth)
                SELECT 'https://push.test/' || email, id, 'k', 'p', 'a' FROM users WHERE email = %s""", (email,))
        chat = conn.execute("SELECT id FROM conversations WHERE bot_id = %s", (bot,)).fetchone()["id"]
        say = "INSERT INTO messages (conversation_id, role, content, kind) VALUES (%s, 'assistant', 'x', %s)"
        conn.execute(say, (chat, "text"))
        assert conn.execute("SELECT count(*) AS n FROM push_deliveries").fetchone()["n"] == 0
        conn.execute(say, (chat, "alert"))
        sent = [row["endpoint"] for row in conn.execute("SELECT endpoint FROM push_deliveries ORDER BY 1").fetchall()]
    assert sent == ["https://push.test/ana@demo.local", "https://push.test/colega@demo.local"]


def test_personal_paths_match_real_routes():
    from app.api import app

    paths = {route.path for route in app.routes if hasattr(route, "path")}
    for item in spaces.PERSONAL:
        assert any(path == item or path.startswith(item + "/") for path in paths), item
