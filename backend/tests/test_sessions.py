"""Sessão: quem usa o app não volta a digitar a senha, e acesso temporário não derruba o login."""

from app.sessions import SESSION_SECONDS
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database
from tests.test_platform import company_of

pytestmark = needs_database


def remaining(database):  # noqa: F811
    with database() as conn:
        return [row["left"] for row in conn.execute(
            """SELECT extract(epoch FROM expires_at - clock_timestamp())::int AS left
               FROM sessions ORDER BY expires_at""").fetchall()]


def expire(database, only_temporary=False):  # noqa: F811
    with database() as conn:
        conn.execute(
            """UPDATE sessions SET expires_at = clock_timestamp() - interval '1 second'
               WHERE NOT %s OR impersonator_id IS NOT NULL""", (only_temporary,))
        conn.commit()


def test_opening_the_app_renews_the_session(database):  # noqa: F811
    ana = login(client())
    with database() as conn:
        conn.execute("UPDATE sessions SET expires_at = clock_timestamp() + interval '1 hour'")
        conn.commit()
    response = ana.get("/api/me")
    assert response.status_code == 200
    cookie = response.headers["set-cookie"]
    assert f"Max-Age={SESSION_SECONDS}" in cookie and "HttpOnly" in cookie
    assert remaining(database)[0] > SESSION_SECONDS - 60


def test_expired_session_is_not_revived(database):  # noqa: F811
    ana = login(client())
    expire(database)
    assert ana.get("/api/me").status_code == 401
    assert remaining(database)[0] < 0


def test_company_access_ends_back_in_own_login(database):  # noqa: F811
    ana = login(client())
    home = ana.get("/api/me").json()["company_id"]
    target, _ = company_of(ana, "bruno@demo.local")
    assert ana.post(f"/api/platform/companies/{target}/access").status_code == 200
    assert ana.get("/api/me").json()["company_id"] == target
    # O acesso de super admin não é esticado por abrir o app.
    assert remaining(database)[0] <= 60 * 60
    expire(database, only_temporary=True)
    me = ana.get("/api/me")
    assert me.status_code == 200, me.text
    assert me.json()["company_id"] == home and me.json()["company_access"] is False
    assert ana.get("/api/bots").status_code == 200


def test_leaving_ends_the_kept_admin_session_too(database):  # noqa: F811
    ana = login(client())
    target, _ = company_of(ana, "bruno@demo.local")
    kept = ana.cookies["dot_session"]
    assert ana.post(f"/api/platform/companies/{target}/access").status_code == 200
    assert ana.post("/api/logout").status_code == 204
    assert ana.get("/api/me").status_code == 401
    assert client().get("/api/me", cookies={"dot_session": kept}).status_code == 401


def test_new_login_forgets_a_kept_admin_session(database):  # noqa: F811
    browser = login(client())
    target, _ = company_of(browser, "bruno@demo.local")
    assert browser.post(f"/api/platform/companies/{target}/access").status_code == 200
    login(browser, "bruno@demo.local")
    expire(database, only_temporary=True)
    with database() as conn:
        conn.execute("""DELETE FROM sessions s USING users u
                        WHERE u.id = s.user_id AND u.email = 'bruno@demo.local'""")
        conn.commit()
    assert browser.get("/api/me").status_code == 401
