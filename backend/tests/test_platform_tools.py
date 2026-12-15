"""Gestão da Plataforma: métricas, ficha da empresa, avisos, sessões e "entrar como"."""

from tests.test_flow import accept_member, client, create_team_bot, database, login, send  # noqa: F401
from tests.test_flow import pytestmark as needs_database

pytestmark = needs_database

BRUNO = "00000000-0000-4000-8000-000000000012"


def bruno_company(ana):
    return ana.get("/api/platform/users", params={"q": "bruno@demo.local"}).json()[0]["company_id"]


def test_metrics_and_company_profile(database, monkeypatch):  # noqa: F811
    ana = login(client())
    login(client(), "bruno@demo.local")
    monkeypatch.setenv("LLM_MODEL", "qwen-plus")
    monkeypatch.setenv("LLM_BASE_URL", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1")
    data = ana.get("/api/platform/metrics").json()
    assert len(data["series"]) == 30
    assert data["kpis"]["dau"] >= 2 and data["kpis"]["mau"] >= 2
    assert {"calls", "errors", "tokens", "latency_ms"} <= set(data["kpis"]["ai"])
    assert "browser" in data["services"] and "jobs" in data["health"]
    assert data["primary_ai"]["provider"] == "mock"
    assert data["primary_ai"]["model"] == "qwen-plus"
    assert data["primary_ai"]["host"] == "dashscope-intl.aliyuncs.com"
    assert set(data["own_credits"]) == {"mode", "month", "packs_left"}
    assert {"used", "limit"} <= set(data["own_credits"]["month"])
    assert login(client(), "bruno@demo.local").get("/api/platform/metrics").status_code == 403

    company_id = bruno_company(ana)
    profile = ana.get(f"/api/platform/companies/{company_id}").json()
    assert profile["name"] == "Estúdio Horizonte" and len(profile["usage"]) == 6
    assert any(m["email"] == "bruno@demo.local" and m["last_seen_at"] for m in profile["members"])

    changed = ana.post(
        f"/api/platform/companies/{company_id}",
        json={"name": "Horizonte Ltda", "notes": "Cliente piloto, fala com o Bruno."},
    )
    assert changed.status_code == 204
    profile = ana.get(f"/api/platform/companies/{company_id}").json()
    assert profile["name"] == "Horizonte Ltda" and profile["notes"].startswith("Cliente piloto")
    actions = [row["action"] for row in ana.get("/api/platform/audit").json()]
    assert actions[:2] == ["company.notes", "company.renamed"]
    filtered = ana.get("/api/platform/audit", params={"action": "company.renamed"}).json()
    assert [row["action"] for row in filtered] == ["company.renamed"]
    assert ana.get("/api/platform/audit", params={"action": "DROP"}).status_code == 422


def test_create_company_and_invite(database):  # noqa: F811
    ana = login(client())
    created = ana.post(
        "/api/platform/companies", json={"name": "Padaria Sol", "email": "dono@padaria.example"}
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["emailed"] is False
    # E-mail existente pode abrir outra empresa: o login escolhe entre as contas dele.
    again = ana.post(
        "/api/platform/companies", json={"name": "Outra", "email": "bruno@demo.local"}
    )
    assert again.status_code == 201, again.text

    owner = client()
    assert accept_member(owner, body["link"].split("#convite=")[1], "Dono")["role"] == "admin"
    extra = ana.post(
        f"/api/platform/companies/{body['company_id']}/invite",
        json={"email": "socio@padaria.example", "role": "member"},
    )
    assert extra.status_code == 201
    assert accept_member(client(), extra.json()["link"].split("#convite=")[1])["role"] == "member"


def test_end_sessions_and_impersonation(database):  # noqa: F811
    ana = login(client())
    bruno = login(client(), "bruno@demo.local")
    assert ana.post(f"/api/platform/users/{BRUNO}/sessions/end").json()["ended"] >= 1
    assert bruno.get("/api/me").status_code == 401

    bruno = login(client(), "bruno@demo.local")
    assert ana.post(f"/api/platform/companies/{bruno_company(ana)}/sessions/end").status_code == 200
    assert bruno.get("/api/me").status_code == 401

    me = ana.get("/api/me").json()
    assert ana.post(f"/api/platform/users/{me['id']}/impersonate").status_code == 409
    assert ana.post(f"/api/platform/users/{BRUNO}/impersonate").status_code == 200
    seen = ana.get("/api/me").json()
    assert seen["email"] == "bruno@demo.local" and seen["impersonated_by"] == me["name"]
    assert ana.get("/api/platform/overview").status_code == 403
    assert ana.post("/api/impersonation/end").status_code == 204
    back = ana.get("/api/me").json()
    assert back["email"] == "ana@demo.local" and back["impersonated_by"] is None
    actions = [row["action"] for row in ana.get("/api/platform/audit").json()]
    assert actions[0] == "user.impersonated"


def test_impersonation_shows_user_bots_and_conversation_history(database):  # noqa: F811
    ana = login(client())
    bruno = login(client(), "bruno@demo.local")
    own_bot = create_team_bot(ana, "Bot da Ana")
    target_bot = create_team_bot(bruno, "Bot do Bruno")
    send(ana, "Mensagem privada da Ana")
    send(bruno, "Mensagem privada do Bruno")
    response = bruno.post(
        "/api/chat", json={"content": "Conversa com o bot do Bruno", "bot_id": target_bot["id"]}
    )
    assert response.status_code == 204, response.text

    assert ana.post(f"/api/platform/users/{BRUNO}/impersonate").status_code == 200
    assert [bot["id"] for bot in ana.get("/api/bots").json()] == [target_bot["id"]]
    main_history = ana.get("/api/chat").json()
    bot_history = ana.get("/api/chat", params={"bot_id": target_bot["id"]}).json()
    assert any(message["content"] == "Mensagem privada do Bruno" for message in main_history)
    assert all(message["content"] != "Mensagem privada da Ana" for message in main_history)
    assert any(message["content"] == "Conversa com o bot do Bruno" for message in bot_history)
    assert ana.get("/api/chat", params={"bot_id": own_bot["id"]}).json() == []

    assert ana.post("/api/impersonation/end").status_code == 204
    assert [bot["id"] for bot in ana.get("/api/bots").json()] == [own_bot["id"]]
    assert any(message["content"] == "Mensagem privada da Ana" for message in ana.get("/api/chat").json())
    assert ana.get("/api/chat", params={"bot_id": target_bot["id"]}).json() == []


def test_announcements(database):  # noqa: F811
    ana = login(client())
    bruno = login(client(), "bruno@demo.local")
    company_id = bruno_company(ana)
    assert ana.post(
        "/api/platform/announcements", json={"message": "Manutenção às 22h", "level": "warning"}
    ).status_code == 201
    assert ana.post(
        "/api/platform/announcements",
        json={"message": "Só para o Horizonte", "company_id": company_id, "days": 3},
    ).status_code == 201
    assert {a["message"] for a in bruno.get("/api/announcements").json()} == {
        "Manutenção às 22h", "Só para o Horizonte"
    }
    assert [a["message"] for a in ana.get("/api/announcements").json()] == ["Manutenção às 22h"]
    listed = ana.get("/api/platform/announcements").json()
    warning = next(a for a in listed if a["level"] == "warning")
    assert warning["live"] is True
    assert ana.post(f"/api/platform/announcements/{warning['id']}/end").status_code == 204
    assert ana.post(f"/api/platform/announcements/{warning['id']}/end").status_code == 404
    assert [a["message"] for a in bruno.get("/api/announcements").json()] == ["Só para o Horizonte"]
    assert bruno.post("/api/platform/announcements", json={"message": "x"}).status_code == 403


def test_error_report_and_company_consumption(database):  # noqa: F811
    from fastapi.testclient import TestClient

    from app.api import app
    from tests.test_flow import HEADERS

    ana = login(client())
    bruno = login(client(), "bruno@demo.local")
    company_id = bruno_company(ana)
    with database() as conn, conn.transaction():
        conn.execute(
            """INSERT INTO llm_usage (company_id, user_id, provider, model, status, latency_ms)
               VALUES (%s, %s, 'openai', 'gpt-x', 429, 30),
                      (%s, %s, 'openai', 'gpt-x', 200, 900)""",
            (company_id, BRUNO, company_id, BRUNO),
        )

    def broken() -> None:
        raise RuntimeError("quebrou de propósito")

    if not any(getattr(route, "path", "") == "/api/test-broken" for route in app.routes):
        app.add_api_route("/api/test-broken", broken)
    cookies = dict(bruno.cookies)
    with TestClient(app, headers=HEADERS, raise_server_exceptions=False, cookies=cookies) as crash:
        response = crash.get("/api/test-broken")
    assert response.status_code == 500 and "registramos" in response.json()["detail"]

    report = ana.get("/api/platform/errors", params={"company": company_id}).json()
    assert report["summary"]["ai_errors"] == 1 and report["summary"]["ai_calls"] == 2
    assert report["groups"][0]["status"] == 429 and report["groups"][0]["total"] == 1
    app_error = next(e for e in report["app"] if e["path"] == "/api/test-broken")
    assert app_error["company"] == "Estúdio Horizonte" and "RuntimeError" in app_error["error"]
    assert "quebrou de propósito" in app_error["detail"]
    other = ana.get("/api/platform/errors", params={"days": 1, "company": BRUNO}).json()
    assert other["summary"]["ai_errors"] == 0
    assert bruno.get("/api/platform/errors").status_code == 403

    profile = ana.get(f"/api/platform/companies/{company_id}").json()
    assert profile["consumption"]["ai"]["calls"] == 2 and profile["consumption"]["ai"]["errors"] == 1
