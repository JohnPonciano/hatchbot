"""Link de recuperação: resposta neutra, uso único, expiração e encerramento de sessões."""

from email.headerregistry import Address

from app.registration import RegistrationSettings
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

pytestmark = needs_database
NEW_PASSWORD = "uma-nova-senha-segura-2026"


def test_password_reset_is_private_and_single_use(database, monkeypatch):  # noqa: F811
    settings = RegistrationSettings("https://zaizai.example.test", "smtp.example.test", 587,
                                    Address(addr_spec="contato@example.test"), "starttls", "", "")
    sent = []
    monkeypatch.setattr("app.api.mail_settings", lambda: settings)
    monkeypatch.setattr(
        "app.password_recovery.send_reset",
        lambda _settings, email, token: sent.append((email, token)) or True,
    )
    visitor = client()
    endpoint = "/api/auth/password/reset/request"
    assert visitor.post(endpoint, json={"email": "ninguem@example.test"}).status_code == 202
    assert visitor.post(endpoint, json={"email": "inválido@example.test"}).status_code == 422
    assert sent == []
    active = login(client())
    assert visitor.post(endpoint, json={"email": "ana@demo.local"}).status_code == 202
    [(email, token)] = sent
    assert email == "ana@demo.local"
    assert visitor.post("/api/auth/password/reset/accept", json={
        "token": token, "password": "curta"
    }).status_code == 422
    assert visitor.post("/api/auth/password/reset/accept", json={
        "token": token, "password": NEW_PASSWORD
    }).status_code == 204
    assert active.get("/api/me").status_code == 401
    assert visitor.post("/api/auth/password/reset/accept", json={
        "token": token, "password": NEW_PASSWORD
    }).status_code == 404
    assert visitor.post("/api/login", json={
        "email": "ana@demo.local", "password": "local-test-fixture"
    }).status_code == 401
    assert visitor.post("/api/login", json={
        "email": "ana@demo.local", "password": NEW_PASSWORD
    }).status_code == 200


def test_expired_reset_does_not_change_password(database, monkeypatch):  # noqa: F811
    settings = RegistrationSettings("https://zaizai.example.test", "smtp.example.test", 587,
                                    Address(addr_spec="contato@example.test"), "starttls", "", "")
    sent = []
    monkeypatch.setattr("app.api.mail_settings", lambda: settings)
    monkeypatch.setattr(
        "app.password_recovery.send_reset",
        lambda _settings, _email, token: sent.append(token),
    )
    visitor = client()
    assert visitor.post("/api/auth/password/reset/request", json={
        "email": "ana@demo.local"
    }).status_code == 202
    from app.auth import token_hash

    with database() as conn:
        conn.execute(
            "UPDATE password_reset_tokens SET expires_at = clock_timestamp() - interval '1 second'"
            " WHERE token_hash = %s", (token_hash(sent[0]),),
        )
    assert visitor.post("/api/auth/password/reset/accept", json={
        "token": sent[0], "password": NEW_PASSWORD
    }).status_code == 404
    assert login(client()).get("/api/me").status_code == 200
