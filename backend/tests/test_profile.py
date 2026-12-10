"""Perfil da pessoa e senha temporária gerada pelo administrador do workspace."""

from tests.test_flow import (  # noqa: F401
    PASSWORD,
    WORK_PASSWORD,
    accept_member,
    client,
    database,
    invite_member,
    login,
)
from tests.test_flow import pytestmark as needs_database

pytestmark = needs_database

NEW_PASSWORD = "uma-senha-bem-nova-123"


def sign_in(browser, email, password):
    return browser.post("/api/login", json={"email": email, "password": password})


def test_person_changes_name_and_password(database):  # noqa: F811
    with client() as browser, client() as other_device:
        login(browser)
        login(other_device)
        renamed = browser.post("/api/me/profile", json={"name": "  Ana Paula  "})
        assert renamed.status_code == 200, renamed.text
        assert renamed.json()["name"] == "Ana Paula"
        assert browser.get("/api/me").json()["name"] == "Ana Paula"
        assert browser.post("/api/me/profile", json={"name": "  "}).status_code == 422

        wrong = browser.post("/api/me/password", json={
            "current_password": "errada", "new_password": NEW_PASSWORD,
        })
        assert wrong.status_code == 403
        short = browser.post("/api/me/password", json={
            "current_password": PASSWORD, "new_password": "curta",
        })
        assert short.status_code == 422
        changed = browser.post("/api/me/password", json={
            "current_password": PASSWORD, "new_password": NEW_PASSWORD,
        })
        assert changed.status_code == 204, changed.text
        # Esta sessão continua; as outras caem.
        assert browser.get("/api/me").status_code == 200
        assert other_device.get("/api/me").status_code == 401
    with client() as fresh:
        assert sign_in(fresh, "ana@demo.local", PASSWORD).status_code == 401
        assert sign_in(fresh, "ana@demo.local", NEW_PASSWORD).status_code == 200


def test_admin_generates_a_temporary_password_that_must_be_changed(database):  # noqa: F811
    with client() as admin, client() as member, client() as outsider:
        admin_id = login(admin).get("/api/me").json()["id"]
        person = accept_member(member, invite_member(admin))
        route = f"/api/workspace/members/{person['id']}/temporary-password"

        assert member.post(route).status_code == 403
        assert member.post(f"/api/workspace/members/{admin_id}/temporary-password").status_code == 403
        login(outsider, "bruno@demo.local")
        assert outsider.post(route).status_code == 404
        assert admin.post(f"/api/workspace/members/{admin_id}/temporary-password").status_code == 409

        issued = admin.post(route)
        assert issued.status_code == 200, issued.text
        temporary = issued.json()["password"]
        assert len(temporary) == 14 and issued.json()["expires_in_hours"] == 72
        # A sessão antiga do membro cai e a senha antiga para de valer.
        assert member.get("/api/me").status_code == 401
        assert sign_in(member, "colega@empresa.local", WORK_PASSWORD).status_code == 401

        entered = sign_in(member, "colega@empresa.local", temporary)
        assert entered.status_code == 200
        assert entered.json()["must_change_password"] is True
        # Até criar a senha, só o perfil e a troca de senha funcionam.
        assert member.get("/api/me").json()["must_change_password"] is True
        assert member.get("/api/bots").status_code == 403
        assert member.get("/api/chat").status_code == 403
        changed = member.post("/api/me/password", json={
            "current_password": temporary, "new_password": NEW_PASSWORD,
        })
        assert changed.status_code == 204, changed.text
        assert member.get("/api/me").json()["must_change_password"] is False
        assert member.get("/api/bots").status_code == 200

        audit = admin.get("/api/workspace").json()["audit"]
        assert audit[0]["action"] == "member_temporary_password"
        assert temporary not in str(audit)


def test_expired_temporary_password_is_refused(database):  # noqa: F811
    with client() as admin, client() as member:
        login(admin)
        person = accept_member(member, invite_member(admin))
        temporary = admin.post(
            f"/api/workspace/members/{person['id']}/temporary-password"
        ).json()["password"]
        with database() as conn:
            conn.execute(
                "UPDATE users SET password_expires_at = clock_timestamp() - interval '1 minute' "
                "WHERE id = %s",
                (person["id"],),
            )
        refused = sign_in(member, "colega@empresa.local", temporary)
        assert refused.status_code == 401
        assert "expirou" in refused.json()["detail"]


def test_suspended_member_gets_no_temporary_password(database):  # noqa: F811
    with client() as admin, client() as member:
        login(admin)
        person = accept_member(member, invite_member(admin))
        admin.post(f"/api/workspace/members/{person['id']}/access", json={"enabled": False})
        refused = admin.post(f"/api/workspace/members/{person['id']}/temporary-password")
        assert refused.status_code == 409


def temporary_session(admin, member):
    """Membro que acabou de entrar com a senha temporária. Devolve o token da sessão."""
    person = accept_member(member, invite_member(admin))
    temporary = admin.post(
        f"/api/workspace/members/{person['id']}/temporary-password"
    ).json()["password"]
    assert sign_in(member, "colega@empresa.local", temporary).json()["must_change_password"]
    return person, temporary, member.cookies.get("dot_session")


def test_workspace_admin_cannot_reset_a_platform_admin(database):  # noqa: F811
    with client() as admin, client() as member:
        login(admin)
        person = accept_member(member, invite_member(admin))
        with database() as conn:
            conn.execute("UPDATE users SET platform_admin = true WHERE id = %s", (person["id"],))
        refused = admin.post(f"/api/workspace/members/{person['id']}/temporary-password")
        assert refused.status_code == 403
        # Nada mudou: a senha dele continua valendo e a sessão segue aberta.
        assert member.get("/api/me").status_code == 200
        assert sign_in(member, "colega@empresa.local", WORK_PASSWORD).status_code == 200
        with database() as conn:
            row = conn.execute(
                "SELECT must_change_password FROM users WHERE id = %s", (person["id"],)
            ).fetchone()
        assert row["must_change_password"] is False
        assert not any(
            event["action"] == "member_temporary_password"
            for event in admin.get("/api/workspace").json()["audit"]
        )


def test_temporary_password_also_blocks_streams_calls_and_uploads(database):  # noqa: F811
    from app import api

    with client() as admin, client() as member:
        login(admin)
        person, temporary, token = temporary_session(admin, member)
        assert token
        with database() as conn:
            bot_id = conn.execute(
                """INSERT INTO bots (company_id, user_id, name, instructions, focus)
                   SELECT company_id, id, 'Meu bot', 'x', 'research' FROM users WHERE id = %s
                   RETURNING id""",
                (person["id"],),
            ).fetchone()["id"]
            conn.execute("UPDATE companies SET allow_external_ai = true")

        origin, host = "http://testserver", "testserver"
        assert api.user_from_token(token) is None
        assert api.websocket_owner(token, origin, host, bot_id) is False
        assert isinstance(api.voice_call_setup(token, origin, host, None), str)
        upload = member.post("/api/attachments", content=b"a,b\n1,2\n",
                             headers={"Content-Type": "text/csv", "X-File-Name": "a.csv"})
        assert upload.status_code == 401
        assert member.get("/api/events").status_code == 401
        # O perfil e a troca de senha continuam abertos.
        assert member.get("/api/me").status_code == 200

        changed = member.post("/api/me/password", json={
            "current_password": temporary, "new_password": NEW_PASSWORD,
        })
        assert changed.status_code == 204
        # Com a senha definitiva, os mesmos caminhos voltam a funcionar.
        assert api.user_from_token(token) is not None
        assert api.websocket_owner(token, origin, host, bot_id) is True
