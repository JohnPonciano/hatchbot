import json

from tests.test_flow import client, login, pytestmark  # noqa: F401

DEMO = "Cruza os leads da campanha com os disparos que falharam e prepara tarefas."


def make_bot(browser, name="Comercial"):
    response = browser.post(
        "/api/bots", json={"name": name, "focus": "research", "instructions": "Cuide do comercial."}
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def chat(browser, bot_id):
    return browser.get("/api/chat", params={"bot_id": bot_id}).json()


def bot_state(browser, bot_id):
    return next(bot for bot in browser.get("/api/bots").json() if bot["id"] == bot_id)


def test_demo_crosses_sends_and_waits_for_approval(database):
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser)
        sent = browser.post("/api/chat", json={"content": DEMO, "bot_id": bot_id})
        assert sent.status_code == 204, sent.text
        messages = chat(browser, bot_id)
        assert [m["kind"] for m in messages] == ["text", "status", "result", "approval"]
        result = messages[2]["payload"]
        assert result["total"] == 3
        assert [row["lead_id"] for row in result["rows"]] == ["FORM-102", "FORM-103"]
        assert result["rows"][0]["in_crm"] is False
        approval = messages[3]
        assert approval["approval_status"] == "pending"
        assert len(approval["payload"]["items"]) == 2
        assert browser.get("/api/followups").json() == []
        state = bot_state(browser, bot_id)
        assert state["needs_you"] is True and state["working"] is False

    with client() as other:
        login(other, "bruno@demo.local")
        stolen = other.post(
            f"/api/approvals/{approval['approval_id']}/decide", json={"decision": "approve"}
        )
        assert stolen.status_code == 404

    with client() as browser:
        login(browser)
        decided = browser.post(
            f"/api/approvals/{approval['approval_id']}/decide", json={"decision": "approve"}
        )
        assert decided.json()["status"] == "approved"
        again = browser.post(
            f"/api/approvals/{approval['approval_id']}/decide", json={"decision": "reject"}
        )
        assert again.json()["status"] == "approved"
        created = browser.get("/api/followups").json()
        assert sorted(task["lead_name"] for task in created) == ["Júlia Prado", "Rafael Lima"]
        assert created[0]["bot_name"] == "Comercial"
        assert "Criei 2 tarefas" in chat(browser, bot_id)[-1]["content"]
        assert bot_state(browser, bot_id)["needs_you"] is False


def test_rejecting_creates_nothing(database):
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser)
        browser.post("/api/chat", json={"content": DEMO, "bot_id": bot_id})
        approval_id = chat(browser, bot_id)[-1]["approval_id"]
        response = browser.post(f"/api/approvals/{approval_id}/decide", json={"decision": "reject"})
        assert response.json()["status"] == "rejected"
        assert browser.get("/api/followups").json() == []
        assert chat(browser, bot_id)[-1]["content"] == "Combinado, não criei as tarefas."


def test_routine_repeats_the_query_without_acting_alone(database):
    from app.worker import process_routine

    with client() as browser:
        login(browser)
        bot_id = make_bot(browser)
        bad = browser.post(
            "/api/routines",
            json={"bot_id": bot_id, "action": "create_followup_tasks", "interval_minutes": 60},
        )
        assert bad.status_code == 422
        created = browser.post(
            "/api/routines",
            json={"bot_id": bot_id, "action": "check_campaign_failures", "interval_minutes": 60},
        )
        assert created.status_code == 201, created.text
        routine = created.json()
        assert "todo dia" not in chat(browser, bot_id)[-1]["content"]
        assert "a cada hora" in chat(browser, bot_id)[-1]["content"]

        with database() as conn:
            assert process_routine(conn) is False
            conn.execute("UPDATE routines SET next_run_at = clock_timestamp()")
            assert process_routine(conn) is True
        kinds = [m["kind"] for m in chat(browser, bot_id)]
        assert kinds[-2:] == ["result", "approval"]
        assert chat(browser, bot_id)[-2]["payload"]["routine"] is True
        assert browser.get("/api/followups").json() == []

        with database() as conn:
            conn.execute("UPDATE routines SET next_run_at = clock_timestamp()")
            assert process_routine(conn) is True
            pending = conn.execute(
                "SELECT count(*) AS n FROM approvals WHERE status = 'pending'"
            ).fetchone()["n"]
        assert pending == 1
        assert "esperando você" in chat(browser, bot_id)[-1]["content"]

        paused = browser.post(f"/api/routines/{routine['id']}", json={"active": False})
        assert paused.json()["active"] is False
        with database() as conn:
            conn.execute("UPDATE routines SET next_run_at = clock_timestamp()")
            assert process_routine(conn) is False
        assert browser.get("/api/routines", params={"bot_id": bot_id}).json()[0]["active"] is False

    with client() as other:
        login(other, "bruno@demo.local")
        assert other.get("/api/routines").json() == []
        hijack = other.post(f"/api/routines/{routine['id']}", json={"active": True})
        assert hijack.status_code == 404


def test_unread_and_read_marker(database):
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser)
        browser.post("/api/chat", json={"content": "oi", "bot_id": bot_id})
        assert bot_state(browser, bot_id)["unread"] == 1
        assert browser.post("/api/chat/read", json={"bot_id": bot_id}).status_code == 204
        assert bot_state(browser, bot_id)["unread"] == 0


def test_new_messages_notify_listeners(database):
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser)
        with database() as listener:
            listener.autocommit = True
            listener.execute("LISTEN dot_events")
            browser.post("/api/chat", json={"content": "oi", "bot_id": bot_id})
            events = [
                json.loads(note.payload) for note in listener.notifies(timeout=2, stop_after=12)
            ]
    messages = [event for event in events if event["type"] == "message"]
    # As etapas ao vivo (step) também chegam como busy; aqui contam só o começo e o fim.
    busy = [event["busy"] for event in events if event["type"] == "busy" and "step" not in event]
    assert {event["bot_id"] for event in messages} == {bot_id}
    assert busy == [True, False]


def test_events_require_login(database):
    with client() as anonymous:
        assert anonymous.get("/api/events").status_code == 401


def test_pinned_bots_come_first_with_a_limit_of_three(database):
    with client() as browser, client() as other:
        login(browser)
        ids = [
            make_bot(browser, name) for name in ("Haerin", "Hanni", "Minjin", "Danielle", "Hyein")
        ]
        pin = lambda bot_id, pinned=True: browser.post(  # noqa: E731
            f"/api/bots/{bot_id}/pin", json={"pinned": pinned}
        )
        assert pin(ids[2]).json() == {"id": ids[2], "pinned": True}
        listed = browser.get("/api/bots").json()
        assert [bot["name"] for bot in listed][:2] == ["Minjin", "Haerin"]
        assert [bot["pinned"] for bot in listed] == [True, False, False, False, False]
        assert pin(ids[2]).status_code == 200  # fixar de novo não muda nada
        assert pin(ids[0]).status_code == 200 and pin(ids[1]).status_code == 200
        assert pin(ids[3]).status_code == 409
        assert pin(ids[0], False).status_code == 200 and pin(ids[3]).status_code == 200
        names = [bot["name"] for bot in browser.get("/api/bots").json() if bot["pinned"]]
        assert names == ["Minjin", "Hanni", "Danielle"]
        login(other, "bruno@demo.local")
        assert other.post(f"/api/bots/{ids[4]}/pin", json={"pinned": True}).status_code == 404
