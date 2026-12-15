"""Painel do dono da plataforma: empresas, usuários, créditos e suspensão."""

from app import platform
from tests.test_flow import PASSWORD, client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

pytestmark = needs_database

BRUNO = "00000000-0000-4000-8000-000000000012"


def company_of(admin, email):
    users = admin.get("/api/platform/users", params={"q": email}).json()
    return users[0]["company_id"], users[0]["id"]


def test_only_platform_admins_reach_the_panel(database):  # noqa: F811
    bruno = login(client(), "bruno@demo.local")
    assert bruno.get("/api/me").json()["platform_admin"] is False
    assert bruno.get("/api/platform/overview").status_code == 403
    assert bruno.post(f"/api/platform/users/{BRUNO}", json={"enabled": False}).status_code == 403
    assert client().get("/api/platform/users").status_code == 401

    ana = login(client())
    assert ana.get("/api/me").json()["platform_admin"] is True
    overview = ana.get("/api/platform/overview").json()
    assert {c["name"] for c in overview["companies"]} >= {"Estúdio Aurora", "Estúdio Horizonte"}
    users = ana.get("/api/platform/users").json()
    assert {u["email"] for u in users} >= {"ana@demo.local", "bruno@demo.local"}
    assert ana.get("/api/platform/users", params={"q": "horiz"}).json()[0]["email"] == (
        "bruno@demo.local"
    )


def test_platform_invites_are_committed_before_mail_delivery(database, monkeypatch):  # noqa: F811
    calls = []

    def send(settings, invite):
        with database() as other:
            assert other.execute(
                "SELECT 1 FROM workspace_invites WHERE company_id = %s AND email = %s",
                (invite["company_id"], invite["email"]),
            ).fetchone()
        calls.append(invite["email"])
        return len(calls) == 1

    monkeypatch.setenv("DOT_PUBLIC_URL", "https://zaizai.example.test")
    monkeypatch.setattr("app.signups.welcome_mail", object)
    monkeypatch.setattr("app.signups.send_welcome", send)
    ana = login(client())
    created = ana.post("/api/platform/companies", json={"name": "Nova empresa", "email": "owner@example.test"})
    assert created.status_code == 201 and created.json()["emailed"] is True
    company_id = created.json()["company_id"]
    retry = ana.post(f"/api/platform/companies/{company_id}/invite", json={"email": "member@example.test"})
    assert retry.status_code == 201 and retry.json()["emailed"] is False
    assert retry.json()["link"].startswith("https://zaizai.example.test/#convite=")
    assert calls == ["owner@example.test", "member@example.test"]


def test_suspending_a_company_logs_everyone_out(database):  # noqa: F811
    ana = login(client())
    bruno = login(client(), "bruno@demo.local")
    company_id, _ = company_of(ana, "bruno@demo.local")
    own_company, _ = company_of(ana, "ana@demo.local")
    assert (
        ana.post(f"/api/platform/companies/{own_company}", json={"suspended": True}).status_code
        == 409
    )

    assert (
        ana.post(f"/api/platform/companies/{company_id}", json={"suspended": True}).status_code
        == 204
    )
    assert bruno.get("/api/me").status_code == 401
    denied = client().post("/api/login", json={"email": "bruno@demo.local", "password": PASSWORD})
    assert denied.status_code == 403 and "suspenso" in denied.json()["detail"]

    assert (
        ana.post(f"/api/platform/companies/{company_id}", json={"suspended": False}).status_code
        == 204
    )
    login(client(), "bruno@demo.local")
    actions = [row["action"] for row in ana.get("/api/platform/audit").json()]
    assert actions[:2] == ["company.reactivated", "company.suspended"]


def test_superadmin_accesses_other_company_without_invite(database, monkeypatch):  # noqa: F811
    ana = login(client())
    target_company, _ = company_of(ana, "bruno@demo.local")
    own_company, _ = company_of(ana, "ana@demo.local")
    # Sem convite e sem virar membro: o mesmo e-mail continua uma conta só na empresa-casa.
    response = ana.post(f"/api/platform/companies/{target_company}/access")
    assert response.status_code == 200, response.text
    me = ana.get("/api/me").json()
    assert me["company_id"] == target_company and me["company"] == "Estúdio Horizonte"
    assert me["home_company_id"] == own_company and me["active_company_id"] == target_company
    assert me["company_access"] is True and me["role"] == "admin"
    # A sessão roda como a linha-sombra do super admin na empresa alvo (não é platform_admin lá).
    assert me["platform_admin"] is False
    assert me["impersonated_by"] is None
    workspace = ana.get("/api/workspace").json()
    assert {m["email"] for m in workspace["members"]} >= {"ana@demo.local", "bruno@demo.local"}
    # Escritas do tenant funcionam com a identidade-sombra: conversa e convite do workspace.
    assert ana.post("/api/chat", json={"content": "oi"}).status_code == 204
    assert ana.post(
        "/api/workspace/invitations", json={"email": "novo@example.test"}
    ).status_code == 201
    # Nada de acesso aninhado a partir da sessão temporária.
    assert ana.post(f"/api/platform/companies/{own_company}/access").status_code in (403, 409)
    assert ana.post(f"/api/platform/users/{BRUNO}/impersonate").status_code in (403, 409)
    assert ana.get("/api/me").json()["company_id"] == target_company
    # Empresa demo fora do modo demo: a sessão de acesso continua válida, login comum não.
    monkeypatch.setenv("DOT_DEMO_MODE", "0")
    assert ana.get("/api/me").status_code == 200
    assert client().post(
        "/api/login", json={"email": "bruno@demo.local", "password": PASSWORD}
    ).status_code == 401
    monkeypatch.setenv("DOT_DEMO_MODE", "1")
    # Sair restaura a sessão original do super admin.
    assert ana.post("/api/company-access/end").status_code == 204
    restored = ana.get("/api/me").json()
    assert restored["company_id"] == own_company and restored["company_access"] is False
    # Login novo continua caindo na empresa-casa, mesmo com a linha-sombra na outra empresa.
    assert login(client()).get("/api/me").json()["company_id"] == own_company
    with database() as conn:
        rows = conn.execute(
            "SELECT company_id, role FROM users WHERE email = %s ORDER BY created_at",
            ("ana@demo.local",),
        ).fetchall()
        assert [(str(r["company_id"]), r["role"]) for r in rows] == [
            (own_company, "admin"), (target_company, "admin")]
    actions = [row["action"] for row in ana.get("/api/platform/audit").json()]
    assert "company.access_started" in actions


def test_company_access_guards(database):  # noqa: F811
    ana = login(client())
    bruno = login(client(), "bruno@demo.local")
    target_company, _ = company_of(ana, "bruno@demo.local")
    own_company, _ = company_of(ana, "ana@demo.local")
    assert bruno.post(f"/api/platform/companies/{own_company}/access").status_code == 403
    assert ana.post(f"/api/platform/companies/{own_company}/access").status_code == 409
    assert ana.post("/api/platform/companies/00000000-0000-4000-8000-000000000099/access").status_code == 404
    assert ana.post(f"/api/platform/companies/{target_company}", json={"suspended": True}).status_code == 204
    assert ana.post(f"/api/platform/companies/{target_company}/access").status_code == 409


def test_platform_default_agent_setting(database, monkeypatch):  # noqa: F811
    from uuid import UUID

    from app import workstation as ws
    from app.integrations import IntegrationOwner

    ana = login(client())
    bruno = login(client(), "bruno@demo.local")
    view = ana.get("/api/platform/settings/default-agent").json()
    assert view["configured"] is None
    assert bruno.get("/api/platform/settings/default-agent").status_code == 403
    assert bruno.put(
        "/api/platform/settings/default-agent", json={"agent": "qwen"}
    ).status_code == 403
    updated = ana.put(
        "/api/platform/settings/default-agent", json={"agent": "opencode"}
    ).json()
    assert updated == {"agent": "opencode", "configured": "opencode", "environment": None}
    # Banco vence o ambiente na máquina padrão de um bot novo.
    monkeypatch.setenv("WORKSTATION_URL", "http://workstation:9100")
    monkeypatch.setenv("LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("LLM_BASE_URL", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1")
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("WORKSTATION_DEFAULT_AGENT", "qwen")
    own_company, ana_id = company_of(ana, "ana@demo.local")
    owner = IntegrationOwner(UUID(own_company), UUID(ana_id))
    with database() as conn:
        assert ws.default_agent(conn) == "opencode"
        assert ws.company_machine(owner, UUID(ana_id), conn).agent == "opencode"
    cleared = ana.put("/api/platform/settings/default-agent", json={"agent": None}).json()
    assert cleared["configured"] is None and cleared["agent"] == "qwen"
    actions = [row["action"] for row in ana.get("/api/platform/audit").json()]
    assert "settings.workstation_default_agent" in actions


def test_platform_model_settings(database, monkeypatch):  # noqa: F811
    from uuid import UUID

    from app import platform_tools, providers, voice
    from app import workstation as ws

    ana = login(client())
    bruno = login(client(), "bruno@demo.local")
    monkeypatch.setenv("LLM_MODEL", "env-equilibrado")
    monkeypatch.setenv("LLM_MODEL_AVANCADO", "env-avancado")
    monkeypatch.delenv("WORKSTATION_MODEL_API_KEY", raising=False)
    view = ana.get("/api/platform/settings/models").json()
    assert view["models"]["chat_avancado"] == {
        "value": "env-avancado", "configured": None, "environment": "env-avancado"}
    assert bruno.put("/api/platform/settings/models", json={}).status_code == 403
    body = {
        "chat_rapido": "qwen3.7-flash", "chat_equilibrado": None,
        "chat_avancado": "qwen3.8-max", "voice_model": "qwen-audio-3.0-realtime-plus",
        "image_model": "qwen-image-2.0-pro", "video_model": "wan2.6-t2v",
        "coding_provider": "opencode", "coding_model": "muse-ember-1.1-free",
    }
    updated = ana.put("/api/platform/settings/models", json=body).json()
    assert updated["models"]["chat_avancado"]["configured"] == "qwen3.8-max"
    assert updated["coding"]["configured_provider"] == "opencode"
    assert updated["coding"]["configured_model"] == "muse-ember-1.1-free"
    # Sem conexão explícita, a leitura cacheada enxerga o que o painel gravou.
    assert providers.tier_model("avancado") == "qwen3.8-max"
    assert ana.get("/api/platform/metrics").json()["primary_ai"]["model"] == "env-equilibrado"
    assert voice.model() == "qwen-audio-3.0-realtime-plus"
    assert providers.image_model() == "qwen-image-2.0-pro"
    assert providers.video_model() == "wan2.6-t2v"
    monkeypatch.setenv("OPENCODE_API_KEY", "oc-test")
    own_company, ana_id = company_of(ana, "ana@demo.local")
    with database() as conn:
        endpoint = ws.server_coding_endpoint("opencode", conn)
        assert endpoint is not None and endpoint[1] == "muse-ember-1.1-free"
        assert endpoint[0].endswith("opencode.ai/inference/openai/v1")
        machine = ws.Machine(
            UUID(ana_id), "", "main", "opencode", None, None, company_id=UUID(own_company))
        assert ws.endpoint_for(machine, conn)["agent_model"] == "muse-ember-1.1-free"
    assert "coder" in platform_tools.classify_model("muse-ember-1.1-free")
    assert platform_tools.classify_model("qwen-image-2.0-pro") == ["image"]
    assert platform_tools.classify_model("wan2.6-t2v") == ["video"]
    assert "voice" in platform_tools.classify_model("qwen-audio-3.0-realtime-plus")
    monkeypatch.setattr(platform_tools, "_catalog_cache", None)
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    catalog = ana.get("/api/platform/settings/model-catalog").json()
    assert any(m["id"] == "muse-ember-1.1-free" for m in catalog["models"])
    actions = [row["action"] for row in ana.get("/api/platform/audit").json()]
    assert "settings.chat_model_avancado" in actions


def test_platform_total_settings(database, monkeypatch):  # noqa: F811
    from app import credits, registration, signups, voice
    from app import workstation as ws

    ana = login(client())
    bruno = login(client(), "bruno@demo.local")
    monkeypatch.setenv("WORKSTATION_URL", "http://workstation:9100")
    monkeypatch.delenv("DOT_SIGNUP_REQUESTS", raising=False)
    view = ana.get("/api/platform/settings").json()
    assert view["features"]["signup_requests"]["configured"] is None
    assert view["features"]["workstation"]["value"] is True
    assert view["mail"]["configured_provider"] is None
    assert bruno.put("/api/platform/settings", json={}).status_code == 403
    body = {
        "signup_requests": False, "registration": True, "voice_enabled": True,
        "workstation_enabled": False, "email_provider": "off",
        "mail_from": "contato@example.test", "public_url": "https://painel.example.test",
        "voice_max_seconds": 90, "voice_call_max_minutes": 30,
        "workstation_job_timeout": 900, "llm_timeout": 42.5, "credit_unit_usd": 0.01,
    }
    updated = ana.put("/api/platform/settings", json=body).json()
    assert updated["features"]["signup_requests"]["configured"] is False
    assert updated["features"]["voice"]["value"] is True
    assert updated["mail"]["configured_provider"] == "off"
    assert updated["mail"]["public_url"] == "https://painel.example.test"
    assert updated["limits"]["voice_max_seconds"]["configured"] == 90
    assert updated["limits"]["credit_unit_usd"]["configured"] == "0.01"
    # Os módulos enxergam o painel na hora (leitura cacheada no mesmo processo).
    assert signups.requests_enabled() is False
    assert registration.registration_enabled() is True
    assert voice.enabled() is True and voice.max_seconds() == 90
    assert credits.credit_unit_usd() == 0.01
    assert ws.configured() is False
    try:
        registration.mail_settings()
    except ValueError as exc:
        assert "desligado" in str(exc)
    else:
        raise AssertionError("e-mail desligado no painel deveria bloquear o envio")
    cleared = ana.put("/api/platform/settings", json={}).json()
    assert cleared["features"]["signup_requests"]["configured"] is None
    assert cleared["mail"]["configured_provider"] is None
    assert signups.requests_enabled() is True
    assert ws.configured() is True


def test_plan_and_courtesy_credits(database):  # noqa: F811
    ana = login(client())
    bruno = login(client(), "bruno@demo.local")
    company_id, _ = company_of(ana, "bruno@demo.local")
    url = f"/api/platform/companies/{company_id}"
    assert ana.post(url, json={"monthly_credits": 20000}).status_code == 204
    assert bruno.get("/api/credits").json()["month"]["limit"] == 20000
    granted = ana.post(url + "/grant", json={"credits": 500, "note": "boas-vindas"})
    assert granted.status_code == 201, granted.text
    status = bruno.get("/api/credits").json()
    assert status["packs_left"] == 500
    assert status["packs"][0]["label"] == "+500 créditos de cortesia"
    overview = ana.get("/api/platform/overview").json()
    row = next(c for c in overview["companies"] if c["id"] == company_id)
    assert row["monthly_credits"] == 20000 and row["packs_left"] == 500
    assert overview["totals"]["packs_revenue_cents"] == 0  # cortesia não é receita
    assert ana.post(url + "/grant", json={"credits": 0}).status_code == 422


def test_user_access_roles_and_super_admins(database):  # noqa: F811
    ana = login(client())
    bruno = login(client(), "bruno@demo.local")
    _, ana_id = company_of(ana, "ana@demo.local")
    url = f"/api/platform/users/{BRUNO}"
    # Bruno é o único admin da empresa dele.
    assert ana.post(url, json={"role": "member"}).status_code == 409
    assert ana.post(f"/api/platform/users/{ana_id}", json={"enabled": False}).status_code == 409
    assert (
        ana.post(f"/api/platform/users/{ana_id}", json={"platform_admin": False}).status_code == 409
    )

    assert ana.post(url, json={"enabled": False}).status_code == 204
    assert bruno.get("/api/me").status_code == 401
    assert ana.post(url, json={"enabled": True, "platform_admin": True}).status_code == 204
    bruno = login(client(), "bruno@demo.local")
    assert bruno.get("/api/platform/overview").status_code == 200
    assert (
        ana.post(
            "/api/platform/users/00000000-0000-4000-8000-0000000000ff", json={"enabled": True}
        ).status_code
        == 404
    )


def test_same_email_in_two_companies_chooses_at_login_and_switches(database):  # noqa: F811
    ana = login(client())
    created = ana.post(
        "/api/platform/companies", json={"name": "Segunda Empresa", "email": "dono@segunda.test"},
    )
    assert created.status_code == 201, created.text
    second_id = created.json()["company_id"]
    invited = ana.post(
        f"/api/platform/companies/{second_id}/invite", json={"email": "ana@demo.local"},
    )
    assert invited.status_code == 201, invited.text
    link = invited.json().get("link") or ""
    token = link.split("#convite=")[-1] if "#convite=" in link else invited.json().get("token")
    assert token, invited.json()
    guest = client()
    accepted = guest.post("/api/auth/invitations/accept", json={
        "token": token, "name": "Ana Segunda", "password": PASSWORD,
    })
    assert accepted.status_code == 201, accepted.text

    # Mesmo e-mail e mesma senha em duas empresas: o login pede a escolha (409 com a lista).
    fresh = client()
    choice = fresh.post("/api/login", json={"email": "ana@demo.local", "password": PASSWORD})
    assert choice.status_code == 409, choice.text
    companies = choice.json()["detail"]["companies"]
    assert {item["name"] for item in companies} == {"Estúdio Aurora", "Segunda Empresa"}

    picked = fresh.post("/api/login", json={
        "email": "ana@demo.local", "password": PASSWORD, "company_id": second_id,
    })
    assert picked.status_code == 200, picked.text
    assert picked.json()["company"] == "Segunda Empresa"

    listing = fresh.get("/api/me/companies").json()
    # A conta da Segunda Empresa não é super admin: só as empresas dela mesma.
    assert listing["platform_admin"] is False
    names = {item["name"]: item for item in listing["companies"]}
    assert names["Segunda Empresa"]["user_id"]
    assert names["Estúdio Aurora"]["user_id"]
    # Na sessão super admin, todas as empresas aparecem (Horizonte via plataforma).
    admin_listing = ana.get("/api/me/companies").json()
    assert admin_listing["platform_admin"] is True
    admin_names = {item["name"]: item for item in admin_listing["companies"]}
    assert admin_names["Estúdio Horizonte"]["via_platform"] is True

    aurora_id = names["Estúdio Aurora"]["company_id"]
    switched = fresh.post("/api/me/switch-company", json={"company_id": aurora_id})
    assert switched.status_code == 200, switched.text
    assert switched.json()["company"] == "Estúdio Aurora"
    # Empresa inexistente para a pessoa é recusada.
    assert fresh.post("/api/me/switch-company", json={
        "company_id": "00000000-0000-4000-8000-0000000000ff",
    }).status_code == 404
def test_plan_limits_merge_extras():
    from app.enterprise import plan_limits

    base = plan_limits({"plan": "essencial"})
    assert base["bots"] == 10 and base["users"] == 5 and base["machines"] == 2
    boosted = plan_limits({
        "plan": "essencial", "extra_bots": 3, "extra_seats": 2, "extra_machines": 1,
    })
    assert boosted["bots"] == 13 and boosted["users"] == 7 and boosted["machines"] == 3
    assert plan_limits({"plan": "escala"})["users"] is None
    assert plan_limits({"plan": "desconhecido"})["label"] == "Essencial"


def test_plan_change_bot_and_seat_limits(database):  # noqa: F811
    ana = login(client())
    own_company, ana_id = company_of(ana, "ana@demo.local")
    changed = ana.post(f"/api/platform/companies/{own_company}", json={"plan": "profissional"})
    assert changed.status_code == 204, changed.text
    detail = ana.get(f"/api/platform/companies/{own_company}").json()
    assert detail["plan"] == "profissional"
    assert detail["monthly_credits"] == 20_000
    assert detail["plan_limits"]["bots"] == 50

    # Volta ao essencial e enche os bots direto no banco: o próximo pela API é recusado.
    assert ana.post(
        f"/api/platform/companies/{own_company}", json={"plan": "essencial", "extra_bots": 0},
    ).status_code == 204
    with database() as conn:
        for index in range(10):
            conn.execute(
                """INSERT INTO bots (company_id, user_id, name, instructions, focus)
                   VALUES (%s, %s, %s, 'x', 'custom')""",
                (own_company, ana_id, f"Bot limite {index}"),
            )
    refused = ana.post("/api/bots", json={
        "name": "Bot onze", "focus": "custom", "instructions": "faz algo",
    })
    assert refused.status_code == 403, refused.text
    assert ana.post(
        f"/api/platform/companies/{own_company}", json={"extra_bots": 1},
    ).status_code == 204
    created = ana.post("/api/bots", json={
        "name": "Bot onze", "focus": "custom", "instructions": "faz algo",
    })
    assert created.status_code == 201, created.text

    # Assentos: completa até o teto do essencial (5) e o convite é recusado.
    with database() as conn:
        active = conn.execute(
            "SELECT count(*) AS n FROM users WHERE company_id = %s AND disabled_at IS NULL",
            (own_company,),
        ).fetchone()["n"]
        for index in range(5 - active):
            conn.execute(
                """INSERT INTO users (id, company_id, email, name, password_hash, role)
                   VALUES (gen_random_uuid(), %s, %s, %s, 'x', 'member')""",
                (own_company, f"extra{index}@empresa.local", f"Extra {index}"),
            )
    invite = ana.post("/api/workspace/invitations", json={"email": "sexto@empresa.local"})
    assert invite.status_code == 403, invite.text
    assert ana.post(
        f"/api/platform/companies/{own_company}", json={"extra_seats": 1},
    ).status_code == 204
    assert ana.post(
        "/api/workspace/invitations", json={"email": "sexto@empresa.local"},
    ).status_code == 201


def test_promote_from_the_command_line(database):  # noqa: F811
    with database() as conn:
        assert platform.promote(conn, "Bruno@Demo.Local")
        assert not platform.promote(conn, "ninguem@demo.local")
    assert login(client(), "bruno@demo.local").get("/api/platform/users").status_code == 200
