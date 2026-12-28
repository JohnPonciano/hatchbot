"""Treino: a primeira resposta aprovada sem conectar nada, e sem nada sair do ZaiZai."""

from app import company, practice
from tests.test_agent import new_bot
from tests.test_company import member
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark  # noqa: F401
from tests.test_spaces import enter, new_space


def queue(person):
    return person.get("/api/approvals/inbox").json()["items"]


def checklist(person):
    return {step["id"]: step["done"] for step in person.get("/api/dashboard/today").json()["checklist"]}


def test_question_asks_for_something_the_company_sells():
    card = company.CompanyProfile(name="Clínica", sells="services", services="Limpeza de pele — R$ 150\nBotox")
    assert practice.question(card) == "Oi! Queria saber o preço de limpeza de pele. Tem horário esta semana?"
    assert practice.question(company.CompanyProfile(name="Loja", sells="products")) == practice.ASKS["products"]


def test_first_reply_is_approved_without_connecting_anything(database):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana, "Lia")
    assert checklist(ana)["approval"] is False
    first = ana.post("/api/practice", json={"bot_id": bot})
    assert first.status_code == 200, first.text
    # Tocar de novo não gasta outra resposta nem cria outro pedido.
    assert ana.post("/api/practice", json={}).json() == first.json()
    [item] = queue(ana)
    assert item["id"] == first.json()["id"] and item["action"] == "practice" and item["editable"]
    assert item["bot"]["name"] == "Lia" and item["customer"] == practice.CUSTOMER and item["body"]
    answer = ana.post(f"/api/approvals/inbox/{item['id']}/decision",
                      json={"decision": "edit", "edited_body": "Oi! Custa R$ 50 e tem horário amanhã."})
    assert answer.status_code == 200 and answer.json()["status"] == "approved", answer.text
    assert queue(ana) == [] and checklist(ana)["approval"] is True
    with database() as conn:
        kept = conn.execute("SELECT content FROM messages ORDER BY id DESC LIMIT 1").fetchone()
        assert kept["content"] == "Oi! Custa R$ 50 e tem horário amanhã."
        assert conn.execute("SELECT count(*) AS n FROM agent_jobs").fetchone()["n"] == 0
        assert conn.execute("SELECT count(*) AS n FROM approval_edits").fetchone()["n"] == 1
    assert ana.post(f"/api/approvals/inbox/{item['id']}/decision", json={"decision": "approve"}).status_code == 409


def test_team_practice_counts_for_the_space(database):  # noqa: F811
    ana = login(client())
    space = new_space(ana)
    enter(ana, space)
    new_bot(ana, "Lia")
    item = ana.post("/api/practice", json={}).json()["id"]
    assert ana.post(f"/api/approvals/inbox/{item}/decision", json={"decision": "approve"}).status_code == 200
    assert checklist(ana)["approval"] is True
    enter(ana, None)
    assert checklist(ana)["approval"] is False


def test_refused_practice_does_not_count_as_first_reply(database):  # noqa: F811
    ana = login(client())
    new_bot(ana, "Lia")
    item = ana.post("/api/practice", json={}).json()["id"]
    assert ana.post(f"/api/approvals/inbox/{item}/decision", json={"decision": "reject"}).json()["status"] == "rejected"
    assert checklist(ana)["approval"] is False


def test_practice_belongs_to_its_person(database):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana, "Lia")
    item = ana.post("/api/practice", json={}).json()["id"]
    member()
    other = login(client(), "colega@demo.local")
    assert queue(other) == []
    assert other.post(f"/api/approvals/inbox/{item}/decision", json={"decision": "approve"}).status_code == 404
    assert other.post("/api/practice", json={"bot_id": bot}).status_code == 409


def test_drafts_speak_for_the_company_and_hide_the_team():
    """Relato do teste: "Vou confirmar com a Bia" chegou ao texto do cliente."""
    from app.providers import DRAFT_PROMPT

    card = company.text(company.CompanyProfile(name="Clínica", manager="Bia"))
    assert company.DISCRETION in card and "a nossa equipe" in DRAFT_PROMPT
