from uuid import uuid4

from app.browser import BrowserStatus, BrowserUnavailable, app_statuses
from tests.test_flow import client, login, pytestmark  # noqa: F401


def create(browser, **extra):
    body = {"name": "Eco", "focus": "research", "instructions": "Teste.", **extra}
    return browser.post("/api/bots", json=body)


def test_bot_tone_and_color_defaults_validation_and_update(database):
    with client() as browser:
        login(browser)
        default = create(browser, name="Padrão")
        assert default.status_code == 201, default.text
        assert (default.json()["tone"], default.json()["color"]) == ("friendly", "pearl")
        custom = create(browser, tone="playful", color="sky").json()
        assert (custom["tone"], custom["color"]) == ("playful", "sky")
        assert create(browser, name="Ruim", tone="xyz").status_code == 422
        assert create(browser, name="Ruim", color="rosa").status_code == 422
        changed = browser.post(
            f"/api/bots/{custom['id']}",
            json={
                "name": "Eco",
                "focus": "analysis",
                "instructions": "Outra.",
                "tone": "formal",
                "color": "gold",
            },
        ).json()
        assert (changed["tone"], changed["color"]) == ("formal", "gold")


def test_mock_reply_uses_bot_tone(database):
    with client() as browser:
        login(browser)
        bot_id = create(browser, tone="playful").json()["id"]
        response = browser.post("/api/chat", json={"content": "oi", "bot_ids": [bot_id]})
        assert response.status_code == 204, response.text
        assert browser.get("/api/chat").json()[-1]["content"].startswith("Eco na área!")


def test_browser_endpoints_are_private_to_the_bot_owner(database, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "app.browser.status",
        lambda bot_id: BrowserStatus(available=True, running=False, apps=app_statuses([])),
    )
    monkeypatch.setattr("app.browser.reset", lambda bot_id: calls.append(bot_id))
    with client() as owner:
        login(owner)
        bot_id = create(owner).json()["id"]
        status = owner.get(f"/api/bots/{bot_id}/browser")
        assert status.status_code == 200 and status.json()["available"] is True
        assert owner.get(f"/api/bots/{uuid4()}/browser").status_code == 404
        assert owner.post(f"/api/bots/{bot_id}/browser/reset").status_code == 204
        assert [str(call) for call in calls] == [bot_id]

        def unavailable(bot_id):
            raise BrowserUnavailable("fora do ar")

        monkeypatch.setattr("app.browser.reset", unavailable)
        failed = owner.post(f"/api/bots/{bot_id}/browser/reset")
        assert failed.status_code == 503 and failed.json()["detail"] == "fora do ar"

    with client() as other:
        login(other, "bruno@demo.local")
        assert other.get(f"/api/bots/{bot_id}/browser").status_code == 404
        assert other.post(f"/api/bots/{bot_id}/browser/reset").status_code == 404
    assert len(calls) == 1


def test_browser_stream_rejects_missing_origin_or_foreign_bot(database):
    import pytest
    from starlette.websockets import WebSocketDisconnect

    with client() as owner:
        login(owner)
        bot_id = create(owner).json()["id"]
        for headers in ({}, {"origin": "http://evil.example"}):
            with (
                pytest.raises(WebSocketDisconnect) as closed,
                owner.websocket_connect(f"/api/bots/{bot_id}/browser/stream", headers=headers),
            ):
                pass
            assert closed.value.code == 1008
    with client() as other:
        login(other, "bruno@demo.local")
        with (
            pytest.raises(WebSocketDisconnect) as closed,
            other.websocket_connect(
                f"/api/bots/{bot_id}/browser/stream", headers={"origin": "http://testserver"}
            ),
        ):
            pass
        assert closed.value.code == 1008


def test_each_bot_has_its_own_conversation_and_preview(database):
    with client() as browser:
        login(browser)
        eco = create(browser, shape="star", color="teal").json()
        lupa = create(browser, name="Lupa", focus="analysis").json()
        assert (eco["shape"], eco["color"]) == ("star", "teal")
        assert create(browser, name="Ruim", shape="triangulo").status_code == 422

        sent = browser.post("/api/chat", json={"content": "oi", "bot_id": eco["id"]})
        assert sent.status_code == 204, sent.text
        eco_chat = browser.get("/api/chat", params={"bot_id": eco["id"]}).json()
        assert [m["role"] for m in eco_chat] == ["user", "assistant"]
        assert eco_chat[-1]["bot_name"] == "Eco"
        assert browser.get("/api/chat", params={"bot_id": lupa["id"]}).json() == []
        assert browser.get("/api/chat").json() == []

        listed = {bot["name"]: bot for bot in browser.get("/api/bots").json()}
        assert listed["Eco"]["last_message"] == eco_chat[-1]["content"]
        assert listed["Lupa"]["last_message"] is None

        both = browser.post(
            "/api/chat", json={"content": "oi", "bot_id": eco["id"], "bot_ids": [lupa["id"]]}
        )
        assert both.status_code == 422

    with client() as other:
        login(other, "bruno@demo.local")
        stolen = other.post("/api/chat", json={"content": "oi", "bot_id": eco["id"]})
        assert stolen.status_code == 404
        assert other.get("/api/chat", params={"bot_id": eco["id"]}).json() == []


def test_proposal_in_bot_chat_is_signed_by_the_bot(database):
    with client() as browser:
        login(browser)
        bot_id = create(browser, name="Vigia", focus="followup").json()["id"]
        browser.post("/api/chat", json={"content": "Me avisa em dois minutos.", "bot_id": bot_id})
        clarification = browser.get("/api/chat", params={"bot_id": bot_id}).json()[-1]
        assert not clarification["proposal_id"]

        browser.post("/api/chat", json={"content": "Me avisa em dois minutos se faltar lead no CRM.", "bot_id": bot_id})
        proposal = browser.get("/api/chat", params={"bot_id": bot_id}).json()[-1]
        assert proposal["proposal_id"]
        confirmed = browser.post(f"/api/proposals/{proposal['proposal_id']}/confirm")
        assert confirmed.status_code == 200, confirmed.text
        last = browser.get("/api/chat", params={"bot_id": bot_id}).json()[-1]
        assert last["bot_name"] == "Vigia" and "confirmado" in last["content"]


def test_delete_bot_cleans_its_history_and_browser_or_preserves_bot_on_failure(database, monkeypatch):
    from tests.test_flow import CHECK, SCHEDULE, confirm, due_now, run_worker

    calls = []

    def retire(bot_id, *, retire):
        assert retire
        calls.append(str(bot_id))

    with client() as owner, client() as other:
        login(owner)
        login(other, "bruno@demo.local")
        doomed = create(owner).json()["id"]
        survivor = create(owner, name="Preservado").json()["id"]
        for text, bot in [(CHECK, doomed), (SCHEDULE, doomed), ("oi", survivor)]:
            response = owner.post("/api/chat", json={"content": text, "bot_id": bot})
            assert response.status_code == 204, response.text
        history = owner.get("/api/chat", params={"bot_id": doomed}).json()
        proposal = next(row["proposal_id"] for row in history if row["proposal_id"])
        task_id = confirm(owner, proposal)
        due_now(database, task_id)
        with database() as conn:
            assert run_worker(conn)
            assert conn.execute("SELECT 1 FROM notifications WHERE task_id = %s", (task_id,)).fetchone()
        history = owner.get("/api/chat", params={"bot_id": doomed}).json()
        endpoint = f"/api/bots/{doomed}/delete"
        monkeypatch.setattr("app.browser.reset", retire)
        assert other.post(endpoint).status_code == 404
        assert calls == []

        def unavailable(*args, **kwargs):
            raise BrowserUnavailable("fora do ar")

        monkeypatch.setattr("app.browser.reset", unavailable)
        failed = owner.post(endpoint)
        assert failed.status_code == 503 and "O bot foi mantido" in failed.json()["detail"]
        assert any(row["id"] == doomed for row in owner.get("/api/bots").json())
        assert owner.get("/api/chat", params={"bot_id": doomed}).json() == history

        monkeypatch.setattr("app.browser.reset", retire)
        response = owner.post(endpoint)
        assert response.status_code == 204, response.text
        assert calls == [doomed]
        assert owner.post(endpoint).status_code == 404
        assert [row["id"] for row in owner.get("/api/bots").json()] == [survivor]
        assert owner.get("/api/chat", params={"bot_id": doomed}).json() == []
        assert owner.get("/api/chat", params={"bot_id": survivor}).json()
        with database() as conn:
            assert conn.execute("SELECT 1 FROM tasks WHERE id = %s", (task_id,)).fetchone() is None
            assert conn.execute("SELECT 1 FROM executions WHERE task_id = %s", (task_id,)).fetchone() is None
            assert conn.execute("SELECT 1 FROM notifications WHERE task_id = %s", (task_id,)).fetchone() is None
