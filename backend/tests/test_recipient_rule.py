"""Sempre para esta pessoa: do cartão ao envio. Outro contato, ou um a mais, volta a pedir."""

from tests import test_mcp
from tests.test_events import chat, make_bot
from tests.test_flow import client, database, login, pytestmark  # noqa: F401
from tests.test_mcp import FakeMcp, add_server, server  # noqa: F401

TEXT = {"type": "string"}


def test_permission_covers_one_contact_from_card_to_send(database, server, monkeypatch):  # noqa: F811
    from app import jobs

    monkeypatch.setattr(test_mcp, "TOOLS", [
        {"name": "mandar_email", "description": "Envia.", "inputSchema": {
            "type": "object", "properties": {"para": TEXT, "copia_email": TEXT, "texto": TEXT}}}])
    with client() as browser:
        login(browser)
        info = add_server(browser, server).json()
        bot_id = make_bot(browser, "Bia")
        browser.post(f"/api/bots/{bot_id}/mcp", json={"server_ids": [info["id"]]})

        def ask(arguments):
            browser.post("/api/chat", json={"content": f"mandar_email {arguments}", "bot_id": bot_id})
            return [m for m in chat(browser, bot_id) if m["kind"] == "approval"][-1]

        def decide(card, scope):
            return browser.post(f"/api/approvals/{card['approval_id']}/decide",
                                json={"decision": "approve", "scope": scope})

        two = ask("para: carla@x.com copia_email: outra@x.com texto: oi")
        assert "recipient" not in two["payload"]
        assert decide(two, "recipient").status_code == 422
        assert browser.get("/api/approval-rules").json() == []

        card = ask("para: carla@x.com texto: oi")
        assert card["payload"]["recipient"] == "carla@x.com" and FakeMcp.calls == []
        assert decide(card, "recipient").status_code == 200
        with database() as conn:
            assert jobs.process_one(conn)
        assert len(FakeMcp.calls) == 1

        # O mesmo contato, com outro texto, vai direto e fica registrado.
        assert ask("para: carla@x.com texto: tchau")["id"] == card["id"]
        assert FakeMcp.calls[-1] == ("mandar_email", {"para": "carla@x.com", "texto": "tchau"})
        assert any(m["kind"] == "mcp" and m["payload"].get("allowed_by") == "recipient" for m in chat(browser, bot_id))

        # Outra pessoa, ou uma cópia a mais, volta a pedir.
        for other in ("para: davi@x.com texto: oi", "para: carla@x.com copia_email: davi@x.com texto: oi"):
            assert ask(other)["payload"]["status"] == "review"
        assert len(FakeMcp.calls) == 2
        rule, = browser.get("/api/approval-rules").json()
        assert rule["recipient"] == "carla@x.com"
        assert browser.delete(f"/api/approval-rules/{rule['id']}").status_code < 300
        assert ask("para: carla@x.com texto: oi")["payload"]["status"] == "review"
        assert len(FakeMcp.calls) == 2
