"""O que é só de quem opera o ZaiZai: testar a IA reserva e ler o registro administrativo."""

from app import fallback
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark  # noqa: F401


def test_only_the_owner_tests_the_reserve(database, monkeypatch):  # noqa: F811
    monkeypatch.delenv("LLM_FALLBACK_BASE_URL", raising=False)
    ana = login(client())
    with database() as conn:
        conn.execute("UPDATE users SET platform_admin = false")
    assert ana.post("/api/platform/reserve/test").status_code in (403, 404)
    with database() as conn:
        conn.execute("UPDATE users SET platform_admin = true")
    answer = ana.post("/api/platform/reserve/test").json()
    assert answer["ok"] is False and "LLM_FALLBACK_BASE_URL" in answer["detail"]

    class Working:
        def complete(self, *_):
            return "ok"

    monkeypatch.setattr(fallback, "reserve", lambda tier: Working())
    assert ana.post("/api/platform/reserve/test").json()["ok"] is True

    class Broken:
        def complete(self, *_):
            raise RuntimeError("chave secreta-123 recusada")

    monkeypatch.setattr(fallback, "reserve", lambda tier: Broken())
    answer = ana.post("/api/platform/reserve/test").json()
    assert answer["ok"] is False and "secreta" not in answer["detail"]


def test_customer_never_sees_the_admin_log(database):  # noqa: F811
    ana = login(client())
    ana.post("/api/workspace/invitations", json={"email": "novo@demo.local", "role": "member"})
    assert ana.get("/api/workspace").json()["audit"]
    with database() as conn:
        conn.execute("UPDATE users SET platform_admin = false")
    assert ana.get("/api/workspace").json()["audit"] == []
