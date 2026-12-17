"""Lote 2: iniciador na auditoria (filtro ninguém assistindo) e mover conversa entre bots."""

from app import enterprise, initiator, platform, platform_tools
from tests.test_agent import new_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

pytestmark = needs_database


def test_audit_records_who_initiated(database):  # noqa: F811
    with database() as conn:
        ana = conn.execute(
            "SELECT id, company_id FROM users WHERE email = 'ana@demo.local'").fetchone()
        with conn.transaction():
            platform.audit(conn, ana["id"], None, "test.person", "ação da pessoa")
            with initiator.initiator_scope("routine", "42"):
                platform.audit(conn, ana["id"], ana["company_id"], "tool.executed", "rotina rodou")
            enterprise.audit(conn, ana["company_id"], ana["id"], "google.executed", "Agenda · criar")
            with initiator.initiator_scope("watch"):
                enterprise.audit(conn, ana["company_id"], ana["id"], "tool.executed", "vigia rodou")

        everyone = platform_tools.history(conn, "", "", None)
        by_subject = {row["subject"]: row["initiator_kind"] for row in everyone}
        assert by_subject["ação da pessoa"] == "person"
        assert by_subject["rotina rodou"] == "routine"

        nobody = platform_tools.history(conn, "", "", None, "nobody")
        subjects = {row["subject"] for row in nobody}
        assert "rotina rodou" in subjects and "ação da pessoa" not in subjects

        people = platform_tools.history(conn, "", "", None, "person")
        subjects = {row["subject"] for row in people}
        assert "ação da pessoa" in subjects and "rotina rodou" not in subjects

        workspace = conn.execute(
            """SELECT action, initiator_kind, initiator_id FROM workspace_audit
               WHERE company_id = %s ORDER BY id DESC LIMIT 2""",
            (ana["company_id"],),
        ).fetchall()
        by_action = {row["action"]: (row["initiator_kind"], row["initiator_id"]) for row in workspace}
        assert by_action["google.executed"] == ("person", None)
        assert by_action["tool.executed"] == ("watch", None)


def test_login_with_other_companys_password_explains(database):  # noqa: F811
    ana = login(client())
    created = ana.post(
        "/api/platform/companies", json={"name": "Empresa Senha", "email": "chefe@senha.test"})
    assert created.status_code == 201, created.text
    second_id = created.json()["company_id"]
    invited = ana.post(
        f"/api/platform/companies/{second_id}/invite", json={"email": "ana@demo.local"})
    assert invited.status_code == 201, invited.text
    link = invited.json().get("link") or ""
    token = link.split("#convite=")[-1] if "#convite=" in link else invited.json().get("token")
    accepted = client().post("/api/auth/invitations/accept", json={
        "token": token, "name": "Ana Outra", "password": "outra-senha-dessa-empresa"})
    assert accepted.status_code == 201, accepted.text

    # Senha da Segunda Empresa não entra na Aurora: o erro diz que a senha é outra.
    aurora = client().post("/api/login", json={
        "email": "ana@demo.local", "password": "outra-senha-dessa-empresa",
    })
    # Sem company_id, a senha só casa na Segunda: login direto nela, sem escolha.
    assert aurora.status_code == 200, aurora.text
    assert aurora.json()["company"] == "Empresa Senha"

    ana_company = ana.get("/api/me").json()["company_id"]
    wrong_company = client().post("/api/login", json={
        "email": "ana@demo.local", "password": "outra-senha-dessa-empresa",
        "company_id": ana_company,
    })
    assert wrong_company.status_code == 401
    assert "senha desta empresa é outra" in wrong_company.json()["detail"]


def test_login_throttles_after_repeated_failures(database):  # noqa: F811
    from app import api as api_module

    api_module._login_failures.clear()
    browser = client()
    for _ in range(api_module.LOGIN_LIMIT):
        attempt = browser.post("/api/login", json={
            "email": "ana@demo.local", "password": "senha-errada"})
        assert attempt.status_code == 401, attempt.text
    blocked = browser.post("/api/login", json={
        "email": "ana@demo.local", "password": "senha-errada"})
    assert blocked.status_code == 429
    api_module._login_failures.clear()


def test_delete_company_removes_tree_and_refuses_own(database):  # noqa: F811
    ana = login(client())
    own_company = ana.get("/api/me").json()["company_id"]
    refused = ana.delete(f"/api/platform/companies/{own_company}")
    assert refused.status_code == 409, refused.text

    created = ana.post("/api/platform/companies", json={
        "name": "Empresa Apagar", "email": "dono@apagar.test"})
    assert created.status_code == 201, created.text
    target_id = created.json()["company_id"]
    invited = ana.post(f"/api/platform/companies/{target_id}/invite",
                       json={"email": "dono@apagar.test"})
    assert invited.status_code == 201, invited.text
    link = invited.json().get("link") or ""
    token = link.split("#convite=")[-1] if "#convite=" in link else invited.json().get("token")
    accepted = client().post("/api/auth/invitations/accept", json={
        "token": token, "name": "Dono Apagar", "password": "senha-do-dono-123"})
    assert accepted.status_code == 201, accepted.text

    owner = client()
    logged = owner.post("/api/login", json={
        "email": "dono@apagar.test", "password": "senha-do-dono-123"})
    assert logged.status_code == 200, logged.text
    bot_id = new_bot(owner, "Bot Apagar")
    sent = owner.post("/api/chat", json={"bot_id": bot_id, "content": "oi"})
    assert sent.status_code == 204, sent.text

    deleted = ana.delete(f"/api/platform/companies/{target_id}")
    assert deleted.status_code == 204, deleted.text
    with database() as conn:
        assert conn.execute(
            "SELECT 1 FROM companies WHERE id = %s", (target_id,)).fetchone() is None
        assert conn.execute(
            "SELECT 1 FROM users WHERE company_id = %s", (target_id,)).fetchone() is None
        assert conn.execute(
            "SELECT 1 FROM bots WHERE company_id = %s", (target_id,)).fetchone() is None
    # O dono não entra mais; a auditoria guardou o registro (sem empresa vinculada).
    assert client().post("/api/login", json={
        "email": "dono@apagar.test", "password": "senha-do-dono-123"}).status_code == 401
    audit_rows = ana.get("/api/platform/audit?action=company.deleted").json()
    assert any("Empresa Apagar" in row["subject"] for row in audit_rows)


def test_switch_company_from_platform_access_session(database):  # noqa: F811
    ana = login(client())
    own_company = ana.get("/api/me").json()["company_id"]
    created = ana.post("/api/platform/companies", json={
        "name": "Empresa Shadow", "email": "chefe@shadow.test"})
    assert created.status_code == 201, created.text
    target_id = created.json()["company_id"]

    accessed = ana.post(f"/api/platform/companies/{target_id}/access")
    assert accessed.status_code == 200, accessed.text
    assert ana.get("/api/me").json()["company_id"] == target_id

    # Da sessão de acesso (shadow), trocar para a própria empresa encerra o shadow.
    switched = ana.post("/api/me/switch-company", json={"company_id": own_company})
    assert switched.status_code == 200, switched.text
    assert switched.json()["company_id"] == own_company
    assert ana.get("/api/me").json()["company_id"] == own_company


def _contents(browser, bot_id):
    chat = browser.get(f"/api/chat?bot_id={bot_id}").json()
    messages = chat if isinstance(chat, list) else chat.get("messages", [])
    return [m["content"] for m in messages]


def test_move_conversation_repoints_history_and_routines(database):  # noqa: F811
    browser = login(client())
    source_bot = new_bot(browser, "Origem")
    target_bot = new_bot(browser, "Destino")
    sent = browser.post("/api/chat", json={
        "bot_id": source_bot, "content": "Lembra que a loja abre às 9h"})
    assert sent.status_code == 204, sent.text
    assert any("Lembra que a loja abre" in text for text in _contents(browser, source_bot))

    routine = browser.post("/api/routines", json={
        "bot_id": source_bot, "action": "check_missing_leads", "interval_minutes": 60})
    assert routine.status_code in (200, 201), routine.text
    routine_id = routine.json()["id"]

    moved = browser.post("/api/conversations/move", json={
        "from_bot_id": source_bot, "to_bot_id": target_bot})
    assert moved.status_code == 200, moved.text
    assert moved.json()["messages"] >= 1

    assert any("Lembra que a loja abre" in text for text in _contents(browser, target_bot))
    assert not any("Lembra que a loja abre" in text for text in _contents(browser, source_bot))

    routines = browser.get(f"/api/routines?bot_id={target_bot}").json()
    routines = routines if isinstance(routines, list) else routines.get("routines", [])
    assert any(row["id"] == routine_id for row in routines)
    source_routines = browser.get(f"/api/routines?bot_id={source_bot}").json()
    source_routines = source_routines if isinstance(source_routines, list) else (
        source_routines.get("routines", []))
    assert not any(row["id"] == routine_id for row in source_routines)
