"""O bot pede na própria conversa o que falta para começar."""

import pytest

from tests.test_access import connect_google, decide, google, owner_of  # noqa: F401
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark  # noqa: F401


def born(browser, focus, **extra):
    made = browser.post("/api/bots?greet=true", json={"name": "Lia", "focus": focus, "instructions": "Ajude.", **extra})
    assert made.status_code == 201, made.text
    return made.json()["id"]


def steps(browser, bot_id):
    return {step["id"]: step for step in browser.get(f"/api/bots/{bot_id}/first-steps").json()}


@pytest.mark.parametrize(("focus", "asked"), [
    ("messages", ["practice", "whatsapp", "company"]), ("schedule", ["agenda"]), ("custom", []),
])
def test_each_bot_asks_only_for_what_its_work_needs(database, google, focus, asked):  # noqa: F811
    ana = login(client())
    bot_id = born(ana, focus)
    chat = ana.get("/api/chat", params={"bot_id": bot_id}).json()
    assert [message["payload"]["action"] for message in chat] == (["first_steps"] if asked else [])
    assert list(steps(ana, bot_id)) == asked


def test_card_follows_what_was_done_elsewhere(database):  # noqa: F811
    ana = login(client())
    bot_id = born(ana, "messages")
    assert not any(step["done"] for step in steps(ana, bot_id).values())
    profile = ana.get("/api/company/profile").json()["profile"]
    ana.put("/api/company/profile", json={**profile, "name": "Loja", "services": "Corte R$ 50", "hours": "9h às 18h"})
    with database() as conn:
        conn.execute("INSERT INTO bot_connections (bot_id, app, status) VALUES (%s, 'whatsapp', 'connected')", (bot_id,))
    practice = ana.post("/api/practice", json={"bot_id": bot_id}).json()["id"]
    assert ana.post(f"/api/approvals/inbox/{practice}/decision", json={"decision": "approve"}).status_code == 200
    assert next(bot for bot in ana.get("/api/bots").json() if bot["id"] == bot_id)["whatsapp"] is True
    assert all(step["done"] for step in steps(ana, bot_id).values())


def test_agenda_is_linked_to_this_bot_without_starting_a_task(database, google):  # noqa: F811
    ana, bruno = login(client()), login(client(), "bruno@demo.local")
    bot_id = born(ana, "schedule")
    path = f"/api/bots/{bot_id}/first-steps"
    assert [item["name"] for item in steps(ana, bot_id)["agenda"]["services"]] == [
        "Google Agenda", "Calendly", "Cal.com"]
    assert bruno.get(path).status_code == 404 and bruno.post(path, json={"service": "agenda"}).status_code == 404
    assert ana.post(path, json={"service": "gmail"}).status_code == 409
    asked = ana.post(path, json={"service": "agenda"}).json()
    # Tocar de novo usa o mesmo pedido.
    assert ana.post(path, json={"service": "agenda"}).json() == asked
    assert decide(ana, asked).json()["connect"] == "agenda"
    company, user = owner_of(ana)
    with database() as conn:
        connect_google(conn, company, user)
    assert decide(ana, asked).json()["status"] == "approved"
    assert steps(ana, bot_id)["agenda"]["done"]
    with database() as conn:
        assert conn.execute("SELECT count(*) AS n FROM agent_jobs WHERE bot_id = %s", (bot_id,)).fetchone()["n"] == 0
