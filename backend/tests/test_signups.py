"""Pedidos de cadastro pela página inicial, avaliados na Plataforma."""

from tests.test_flow import accept_member, client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

pytestmark = needs_database

ASK = {
    "email": "Maria@Loja.example",
    "name": "Maria Souza",
    "phone": "(11) 99999-1234",
    "company": "Loja da Maria",
    "source": "instagram",
}


def ask(browser, **change):
    return browser.post("/api/auth/registration/access", json={**ASK, **change})


def pending(admin):
    return admin.get("/api/platform/signups").json()


def test_request_lands_in_the_platform_queue(database, monkeypatch):  # noqa: F811
    received = []
    monkeypatch.setattr("app.signups.welcome_mail", lambda: object())
    monkeypatch.setattr("app.signups.send_received", lambda *args: received.append(args))
    visitor = client()
    assert visitor.get("/api/auth/config").json()["signup_requests"] is True
    assert ask(visitor).status_code == 202
    assert ask(visitor, name="Maria S.", phone="+55 11 98888-7777", company="", source="indicacao",
               source_detail="Pedro").status_code == 202
    assert len(received) == 1
    assert received[0][1:] == ("maria@loja.example", "Maria Souza")
    assert ask(visitor, source="tv").status_code == 422
    assert ask(visitor, name="").status_code == 422
    assert ask(visitor, phone="abc").status_code == 422
    assert visitor.post("/api/auth/registration/access", json={k: v for k, v in ASK.items()
                                                          if k != "phone"}).status_code == 422
    # Quem já tem conta recebe a mesma resposta, mas nada entra na fila.
    assert ask(visitor, email="bruno@demo.local").status_code == 202

    bruno = login(client(), "bruno@demo.local")
    assert bruno.get("/api/platform/signups").status_code == 403
    assert visitor.get("/api/platform/signups").status_code == 401

    ana = login(client())
    queue = pending(ana)
    assert len(queue) == 1
    row = queue[0]
    assert row["email"] == "maria@loja.example" and row["name"] == "Maria S."
    assert row["phone"] == "+55 11 98888-7777"
    assert row["company"] is None and row["source"] == "indicacao"
    assert row["source_detail"] == "Pedro"
    assert ana.get("/api/platform/overview").json()["totals"]["signups_pending"] == 1


def test_approving_creates_the_workspace_and_invite(database, monkeypatch):  # noqa: F811
    sent = []
    from app.registration import RegistrationSettings
    from email.headerregistry import Address

    settings = RegistrationSettings("https://zaizai.example.test", "smtp.example.test", 587,
                                    Address(addr_spec="contato@example.test"), "starttls", "", "")
    monkeypatch.setattr("app.signups.welcome_mail", lambda: settings)
    monkeypatch.setattr("app.signups.send_received", lambda *_args: True)
    monkeypatch.setattr("app.signups.send_welcome", lambda mail, approved: sent.append(approved) or True)
    assert ask(client()).status_code == 202
    ana = login(client())
    request_id = pending(ana)[0]["id"]
    approved = ana.post(f"/api/platform/signups/{request_id}/approve", json={"company": ""})
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert body["company"] == "Loja da Maria" and body["emailed"] is True
    assert body["link"].startswith("https://zaizai.example.test/#convite=")
    assert len(sent) == 1 and sent[0]["link"] == body["link"]
    token = body["link"].split("#convite=")[1]
    assert ana.post(f"/api/platform/signups/{request_id}/approve", json={}).status_code == 409
    assert pending(ana) == []
    done = ana.get("/api/platform/signups", params={"status": "approved"}).json()
    assert done[0]["decided_by"] and done[0]["company_id"] == body["company_id"]

    maria = client()
    person = accept_member(maria, token, "Maria Souza")
    assert person["role"] == "admin"
    assert maria.get("/api/workspace").json()["name"] == "Loja da Maria"
    actions = [row["action"] for row in ana.get("/api/platform/audit").json()]
    assert actions[0] == "signup.approved"

    # Com conta criada, um novo pedido não entra mais na fila.
    assert ask(client()).status_code == 202
    assert pending(ana) == []


def test_rejecting_and_rate_limit(database):  # noqa: F811
    visitor = client()
    assert ask(visitor, email="joao@ex.example", company="").status_code == 202
    ana = login(client())
    row = pending(ana)[0]
    assert ana.post(f"/api/platform/signups/{row['id']}/reject").status_code == 204
    assert pending(ana) == []
    assert ana.get("/api/platform/signups", params={"status": "rejected"}).json()[0]["email"] == (
        "joao@ex.example"
    )
    assert ana.get("/api/platform/audit").json()[0]["action"] == "signup.rejected"

    statuses = [ask(visitor, email=f"p{i}@ex.example").status_code for i in range(12)]
    assert statuses.count(429) >= 2
