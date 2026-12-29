import os
import subprocess
import sys
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="Configure TEST_DATABASE_URL para rodar a integração com PostgreSQL.",
)

HEADERS = {"X-Dot-Request": "1"}
PASSWORD = "local-test-fixture"
CHECK = "Tem lead de formulário que não chegou no CRM?"
SCHEDULE = "Me avisa em dois minutos se ainda tem lead faltando."
RECALL = "E o lead de antes?"


@pytest.fixture
def database(monkeypatch):
    from psycopg import connect, sql
    from psycopg.conninfo import make_conninfo

    from app.bootstrap import seed
    from app.db import connect as app_connect
    from app.db import migrate

    admin_url = os.environ["TEST_DATABASE_URL"]
    schema = "dot_test_" + uuid4().hex
    conninfo = make_conninfo(admin_url, options=f"-csearch_path={schema}")
    with connect(admin_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            monkeypatch.setenv("DATABASE_URL", conninfo)
            monkeypatch.setenv("LLM_PROVIDER", "mock")
            # Nos testes o chat responde dentro da requisição; test_smart cobre o segundo plano.
            monkeypatch.setenv("CHAT_BACKGROUND", "0")
            with app_connect() as conn:
                migrate(conn)
                migrate(conn)
                seed(conn, PASSWORD)
            yield app_connect
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def client():
    from app.api import app

    return TestClient(app, headers=HEADERS)


def login(browser, email="ana@demo.local"):
    response = browser.post("/api/login", json={"email": email, "password": PASSWORD})
    if response.status_code == 409:
        # Mesmo e-mail em mais de uma empresa: o helper escolhe a primeira (casa principal).
        companies = response.json()["detail"]["companies"]
        response = browser.post("/api/login", json={
            "email": email, "password": PASSWORD, "company_id": companies[0]["company_id"],
        })
    assert response.status_code == 200, response.text
    assert "HttpOnly" in response.headers["set-cookie"]
    return browser


def send(browser, content):
    response = browser.post("/api/chat", json={"content": content})
    assert response.status_code == 204, response.text
    return browser.get("/api/chat").json()[-1]


def propose(browser):
    message = send(browser, SCHEDULE)
    assert message["proposal_id"]
    assert message["run_at"]
    assert message["task_id"] is None
    return message["proposal_id"]


def confirm(browser, proposal_id):
    response = browser.post(f"/api/proposals/{proposal_id}/confirm")
    assert response.status_code == 200, response.text
    return response.json()["id"]


def due_now(database, task_id):
    with database() as conn:
        conn.execute("UPDATE tasks SET run_at = clock_timestamp() WHERE id = %s", (task_id,))


def run_worker(conn):
    from app.worker import process_one

    return process_one(conn)


def test_demo_check_and_return_to_saved_result(database):
    with client() as browser:
        assert browser.get("/api/chat").status_code == 401
        login(browser)
        message = send(browser, CHECK)
        assert "FORM-102 — Campanha de inverno" in message["content"]
        assert "FORM-103 — Pedido de demonstração" in message["content"]
        assert "FORM-101" not in message["content"]
        assert "FORM-202" not in message["content"]
        assert "demonstração" in message["content"] and "UTC" in message["content"]
    with database() as conn:
        conn.execute(
            "INSERT INTO crm_records SELECT company_id, lead_id FROM form_leads ON CONFLICT DO NOTHING"
        )
    with client() as browser:
        login(browser)
        assert browser.get("/api/chat").json()[-1] == message
        assert "FORM-102" in send(browser, RECALL)["content"]
        assert "Todos os leads" in send(browser, CHECK)["content"]
    with database() as conn:
        assert conn.execute("SELECT count(*) AS n FROM tool_results").fetchone()["n"] == 2


def test_proposal_requires_explicit_approval_and_can_expire(database):
    with client() as browser:
        login(browser)
        proposal = propose(browser)
        assert browser.post(f"/api/proposals/{uuid4()}/confirm").status_code == 404
        assert browser.post("/api/tasks", json={"proposal_id": proposal}).status_code == 405
        assert "botão" in send(browser, "Confirmo")["content"]
        assert browser.get("/api/tasks").json() == []
        with database() as conn:
            assert not run_worker(conn)
            conn.execute(
                "UPDATE proposals SET run_at = clock_timestamp() WHERE id = %s", (proposal,)
            )
        assert browser.post(f"/api/proposals/{proposal}/confirm").status_code == 409
        assert browser.get("/api/tasks").json() == []


def test_worker_runs_after_client_closes_and_reprocessing_is_idempotent(database):
    with client() as browser:
        login(browser)
        proposal = propose(browser)
        task = confirm(browser, proposal)
        assert confirm(browser, proposal) == task
        assert browser.get("/api/tasks").json()[0]["status"] == "pending"
        session = browser.cookies.get("dot_session")

    due_now(database, task)
    worker = subprocess.Popen([sys.executable, "-m", "app.worker"])
    try:
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            assert worker.poll() is None
            with database() as conn:
                count = conn.execute("SELECT count(*) AS n FROM notifications").fetchone()["n"]
            if count:
                break
            time.sleep(0.1)
        else:
            pytest.fail("O processo worker não notificou dentro do prazo.")
    finally:
        worker.terminate()
        worker.wait(timeout=5)

    with database() as conn:
        conn.execute("UPDATE tasks SET status = 'pending' WHERE id = %s", (task,))
        conn.commit()
        assert run_worker(conn)
        assert not run_worker(conn)
        for table in ("executions", "tool_results", "notifications"):
            from psycopg import sql

            count = conn.execute(
                sql.SQL("SELECT count(*) AS n FROM {}").format(sql.Identifier(table))
            ).fetchone()["n"]
            assert count == 1

    with client() as reopened:
        assert session is not None
        reopened.cookies.set("dot_session", session)
        assert reopened.get("/api/tasks").json()[0]["status"] == "completed"
        notice = reopened.get("/api/notifications").json()[0]
        assert "FORM-102" in notice["content"]
        assert reopened.post(f"/api/notifications/{notice['id']}/read").status_code == 204
        assert reopened.get("/api/notifications").json()[0]["read_at"]
        assert "FORM-103" in send(reopened, RECALL)["content"]


def test_clear_check_cancel_and_failure(database, monkeypatch):
    with client() as browser:
        login(browser)
        cleared = confirm(browser, propose(browser))
        cancelled = confirm(browser, propose(browser))
        failed = confirm(browser, propose(browser))
        assert browser.post(f"/api/tasks/{cancelled}/cancel").status_code == 204
        with database() as conn:
            conn.execute(
                "INSERT INTO crm_records SELECT company_id, lead_id FROM form_leads ON CONFLICT DO NOTHING"
            )
        due_now(database, cleared)
        due_now(database, cancelled)
        with database() as conn:
            assert run_worker(conn)
            assert not run_worker(conn)
        assert browser.get("/api/notifications").json() == []

        def fail(*args):
            raise RuntimeError("simulated check failure")

        monkeypatch.setattr("app.worker.check_leads", fail)
        due_now(database, failed)
        with database() as conn:
            assert run_worker(conn)
        tasks = {task["id"]: task for task in browser.get("/api/tasks").json()}
        assert tasks[cleared]["status"] == "completed" and tasks[cleared]["missing_count"] == 0
        assert tasks[cancelled]["status"] == "cancelled" and tasks[cancelled]["finished_at"] is None
        assert tasks[failed]["status"] == "failed" and tasks[failed]["error"]
        assert browser.get("/api/notifications").json() == []


def test_isolation_by_company_and_by_user_in_same_company(database):
    from app.auth import hash_password
    from app.bootstrap import COMPANY_A

    with database() as conn:
        conn.execute(
            "INSERT INTO users VALUES (%s, %s, %s, %s, %s)",
            (uuid4(), COMPANY_A, "other@demo.local", "Other", hash_password(PASSWORD)),
        )
    with client() as owner:
        login(owner)
        assert "FORM-102" in send(owner, CHECK)["content"]
        proposal = propose(owner)
        task = confirm(owner, proposal)
        due_now(database, task)
        with database() as conn:
            assert run_worker(conn)
        notice_id = owner.get("/api/notifications").json()[0]["id"]
    for email in ("bruno@demo.local", "other@demo.local"):
        with client() as another:
            login(another, email)
            assert another.get("/api/chat").json() == []
            assert another.get("/api/tasks").json() == []
            assert another.get("/api/notifications").json() == []
            assert "Ainda não há" in send(another, RECALL)["content"]
            assert another.post(f"/api/proposals/{proposal}/confirm").status_code == 404
            assert another.post(f"/api/tasks/{task}/cancel").status_code == 404
            assert another.post(f"/api/notifications/{notice_id}/read").status_code == 404
            assert (
                another.post(
                    "/api/chat", json={"content": CHECK, "user_id": str(uuid4())}
                ).status_code
                == 422
            )
            if email == "bruno@demo.local":
                assert "FORM-202" in send(another, CHECK)["content"]
                assert "FORM-102" not in send(another, RECALL)["content"]


def test_real_configuration_error_is_visible_without_fallback(database, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai_compatible")
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    with client() as browser:
        login(browser)
        response = browser.post("/api/chat", json={"content": CHECK})
        assert response.status_code == 502
        assert "LLM_BASE_URL" in browser.get("/api/chat").json()[-1]["content"]
    with database() as conn:
        assert conn.execute("SELECT count(*) AS n FROM tool_results").fetchone()["n"] == 0


def create_team_bot(
    browser, name, focus="research", instructions="Divida o trabalho com a equipe."
):
    response = browser.post(
        "/api/bots", json={"name": name, "focus": focus, "instructions": instructions}
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_bots_work_in_selected_order_and_reuse_a_check(database):
    with client() as browser:
        login(browser)
        reviewer = create_team_bot(browser, "Lupa", "analysis")
        researcher = create_team_bot(browser, "Radar")
        response = browser.post(
            "/api/chat",
            json={
                "content": CHECK,
                "bot_ids": [researcher["id"], reviewer["id"]],
            },
        )
        assert response.status_code == 204, response.text
        messages = browser.get("/api/chat").json()
        assert [message["bot_name"] for message in messages] == [None, "Radar", "Lupa"]
        assert "FORM-102" in messages[1]["content"]
        assert "Complementando Radar" in messages[2]["content"]
        assert "Campanha de inverno (1)" in messages[2]["content"]

        changed = browser.post(
            f"/api/bots/{reviewer['id']}",
            json={
                "name": "Revisora",
                "focus": "analysis",
                "instructions": "Faça um resumo por origem.",
            },
        )
        assert changed.status_code == 200, changed.text
        assert browser.get("/api/bots").json()[0]["name"] == "Revisora"
        assert browser.get("/api/chat").json()[-1]["bot_name"] == "Lupa"
    with database() as conn:
        assert conn.execute("SELECT count(*) AS n FROM tool_results").fetchone()["n"] == 1


def test_team_makes_one_proposal_and_requires_user_confirmation(database):
    with client() as browser:
        login(browser)
        ids = [
            create_team_bot(browser, "Radar")["id"],
            create_team_bot(browser, "Vigia", "followup")["id"],
            create_team_bot(browser, "Vigia secundário", "followup")["id"],
        ]
        response = browser.post("/api/chat", json={"content": SCHEDULE, "bot_ids": ids})
        assert response.status_code == 204, response.text
        proposals = [
            message for message in browser.get("/api/chat").json() if message["proposal_id"]
        ]
        assert len(proposals) == 1 and proposals[0]["bot_name"] == "Vigia"
        assert browser.get("/api/tasks").json() == []
        task = confirm(browser, proposals[0]["proposal_id"])
        assert browser.get("/api/tasks").json()[0]["id"] == task


def test_bot_profiles_are_private_and_validated(database):
    with client() as owner:
        login(owner)
        bot_id = create_team_bot(owner, "Radar")["id"]
        duplicate = owner.post(
            "/api/bots",
            json={
                "name": "radar",
                "focus": "research",
                "instructions": "Checar CRM.",
            },
        )
        assert duplicate.status_code == 409
        second_id = create_team_bot(owner, "Revisor", "analysis")["id"]
        rename = owner.post(
            f"/api/bots/{second_id}",
            json={"name": "Radar", "focus": "analysis", "instructions": "Checar CRM."},
        )
        assert rename.status_code == 409
        for ids in ([bot_id, bot_id], [bot_id] * 5, ["wrong"]):
            assert (
                owner.post("/api/chat", json={"content": CHECK, "bot_ids": ids}).status_code == 422
            )
        assert owner.get("/api/chat").json() == []

    with client() as other:
        assert other.get("/api/bots").status_code == 401
        login(other, "bruno@demo.local")
        assert other.get("/api/bots").json() == []
        result = other.post("/api/chat", json={"content": CHECK, "bot_ids": [bot_id]})
        assert result.status_code == 404
        assert other.get("/api/chat").json() == []
        overwrite = other.post(
            f"/api/bots/{bot_id}",
            json={
                "name": "Bruno",
                "focus": "analysis",
                "instructions": "Checar CRM.",
            },
        )
        assert overwrite.status_code == 404


def test_bot_round_sends_profiles_and_teammate_context_to_provider(database, monkeypatch):
    from app.providers import Check, Reply

    received = []

    class Provider:
        def decide(self, context):
            received.append(context.model_copy(deep=True))
            if len(received) == 1:
                return Check()
            return Reply(text="Recebi a contribuição do primeiro bot.")

    # Cada nível monta o próprio provedor; aqui todos usam o falso.
    monkeypatch.setattr("app.integrations.configured_provider", lambda tier="equilibrado": Provider())
    with client() as browser:
        login(browser)
        analyst = create_team_bot(browser, "Lupa", "analysis", "Faça um resumo por origem.")
        analyst_id = analyst["id"]
        researcher_id = create_team_bot(browser, "Radar")["id"]
        response = browser.post(
            "/api/chat",
            json={
                "content": CHECK,
                "bot_ids": [researcher_id, analyst_id],
            },
        )
        assert response.status_code == 204, response.text
        assert (
            browser.get("/api/chat").json()[-1]["content"]
            == "Recebi a contribuição do primeiro bot."
        )
    first, second = received
    assert first.bot.name == "Radar"
    assert not first.teammate_replies
    # O briefing guardado começa com o texto da pessoa e ganha as skills embutidas na criação.
    assert second.bot.instructions.startswith("Faça um resumo por origem.")
    assert "Skills embutidas" in second.bot.instructions
    assert second.teammate_replies[0].bot_name == "Radar"
    assert second.turn_check.missing[0].lead_id == "FORM-102"


def test_integrations_control_chat_without_exposing_keys(database, monkeypatch, tmp_path):
    import json

    import httpx

    from app.secret_store import initialize_key

    monkeypatch.setenv("DOT_INTEGRATIONS_KEY_FILE", str(tmp_path / "integration.key"))
    initialize_key()
    live_client = httpx.Client
    requests = []

    def handler(request):
        assert request.headers["x-goog-api-key"] == "synthetic-private-token"
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/demo-model",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                    ]
                },
            )
        data = json.loads(request.content)
        context = json.loads(data["contents"][0]["parts"][0]["text"])
        requests.append(context)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": '{"action":"reply","text":"Resposta da integração."}'},
                            ]
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(
        "app.native_providers.httpx.Client",
        lambda **options: live_client(transport=httpx.MockTransport(handler), **options),
    )
    incoming = {
        "provider": "gemini",
        "model": "demo-model",
        "api_key": "synthetic-private-token",
    }
    with client() as owner:
        assert owner.get("/api/integrations").status_code == 401
        login(owner)
        assert owner.get("/api/integrations").json()["provider"] == "server"
        assert owner.post("/api/integrations/models", json=incoming).json() == ["demo-model"]
        assert owner.post("/api/integrations/test", json=incoming).status_code == 204
        assert not requests[0]["history"]
        assert owner.get("/api/chat").json() == []
        response = owner.post("/api/integrations", json=incoming)
        assert response.status_code == 200, response.text
        assert response.json() == {
            "provider": "gemini",
            "model": "demo-model",
            "model_fast": "",
            "model_advanced": "",
            "has_key": True,
            "local_endpoint": "",
        }
        assert owner.get("/api/integrations").json() == response.json()
        assert "Resposta da integração." in send(owner, "Olá")["content"]
        assert requests[1]["message"] == "Olá"
        assert (
            owner.post(
                "/api/integrations/test", json={"provider": "gemini", "model": "demo-model"}
            ).status_code
            == 204
        )
        invalid = owner.post(
            "/api/integrations", json={**incoming, "api_key": "malformed private-key"}
        )
        assert invalid.status_code == 422 and "private-key" not in invalid.text

    with database() as conn:
        stored = conn.execute("SELECT encrypted_key FROM llm_integrations").fetchone()[
            "encrypted_key"
        ]
        assert incoming["api_key"] not in stored

    with client() as other:
        login(other, "bruno@demo.local")
        assert other.get("/api/integrations").json() == {
            "provider": "server",
            "model": "",
            "model_fast": "",
            "model_advanced": "",
            "has_key": False,
            "local_endpoint": "",
        }
        assert (
            other.post("/api/integrations/models", json={"provider": "gemini"}).status_code == 422
        )
        assert "FORM-202" in send(other, CHECK)["content"]

    with client() as owner:
        login(owner)
        assert owner.post("/api/integrations", json={"provider": "mock"}).json()["has_key"] is False
        assert "FORM-102" in send(owner, CHECK)["content"]
    with database() as conn:
        assert (
            conn.execute("SELECT encrypted_key FROM llm_integrations").fetchone()["encrypted_key"]
            is None
        )


WORK_PASSWORD = "new-work-fixture-2026"
HANNI_REQUEST = "Preciso de um bot para acompanhar os leads do CRM."


def invite_member(admin, email="colega@empresa.local", role="member"):
    response = admin.post("/api/workspace/invitations", json={"email": email, "role": role})
    assert response.status_code == 201, response.text
    return response.json()["token"]


def test_workspace_invite_emails_after_commit_and_keeps_manual_link(database, monkeypatch):
    from types import SimpleNamespace

    sent = []
    monkeypatch.setattr(
        "app.api.signups.welcome_mail",
        lambda: SimpleNamespace(public_url="https://zaizai.example.test"),
    )

    def send_after_commit(_settings, email, company, role, link):
        with database() as conn:
            stored = conn.execute(
                "SELECT token_hash FROM workspace_invites WHERE email = %s", (email,)
            ).fetchone()
        assert stored is not None
        sent.append((email, company, role, link))
        return True

    monkeypatch.setattr("app.api.signups.send_member_invite", send_after_commit)
    with client() as admin:
        login(admin)
        response = admin.post(
            "/api/workspace/invitations", json={"email": "novo@empresa.local", "role": "member"}
        )
        assert response.status_code == 201, response.text
        created = response.json()
        assert created["emailed"] is True
        assert sent == [(
            "novo@empresa.local", "Estúdio Aurora", "member",
            f"https://zaizai.example.test/#convite={created['token']}",
        )]
        monkeypatch.setattr("app.api.signups.send_member_invite", lambda *_args: False)
        failed = admin.post(
            "/api/workspace/invitations", json={"email": "outro@empresa.local"}
        )
        assert failed.status_code == 201
        assert failed.json()["emailed"] is False
        assert failed.json()["token"]
        monkeypatch.setattr("app.api.signups.welcome_mail", lambda: None)
        no_provider = admin.post(
            "/api/workspace/invitations", json={"email": "sem-envio@empresa.local"}
        )
        assert no_provider.status_code == 201
        assert no_provider.json()["emailed"] is False
        assert no_provider.json()["token"]


def test_workspace_invite_keeps_token_when_mail_cannot_be_built(database, monkeypatch):
    from email.headerregistry import Address

    from app.registration import SendGridSettings

    mail = SendGridSettings(
        "https://zaizai.example.test", Address(addr_spec="noreply@example.test"), "SG.test.key"
    )
    monkeypatch.setattr("app.api.signups.welcome_mail", lambda: mail)
    with client() as admin, client() as recipient:
        login(admin)
        for email in ("joão@empresa.local", "valid@empresa.local"):
            if email == "valid@empresa.local":
                with database() as conn:
                    conn.execute(
                        """UPDATE companies SET name = %s WHERE id = (
                           SELECT company_id FROM users WHERE email = %s)""",
                        ("Estúdio\nAurora", "ana@demo.local"),
                    )
            response = admin.post(
                "/api/workspace/invitations", json={"email": email, "role": "member"}
            )
            assert response.status_code == 201, response.text
            created = response.json()
            assert created["emailed"] is False
            assert created["token"]
            preview = recipient.post(
                "/api/auth/invitations/preview", json={"token": created["token"]}
            )
            assert preview.status_code == 200
            assert preview.json()["email"] == email


def accept_member(browser, token, name="Colega"):
    response = browser.post(
        "/api/auth/invitations/accept",
        json={
            "token": token,
            "name": name,
            "password": WORK_PASSWORD,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_enterprise_invite_role_scope_and_one_time_link(database):
    with client() as admin, client() as member, client() as outsider:
        login(admin)
        login(outsider, "bruno@demo.local")
        token = invite_member(admin, "Colega@Empresa.local")
        assert member.get("/api/workspace").status_code == 401
        preview = member.post("/api/auth/invitations/preview", json={"token": token}).json()
        assert preview["company"] == "Estúdio Aurora" and preview["email"] == "colega@empresa.local"
        person = accept_member(member, token)
        assert person["role"] == "member" and member.get("/api/me").status_code == 200
        assert member.get("/api/workspace").status_code == 403
        assert (
            member.post(
                "/api/workspace/invitations", json={"email": "outro@empresa.local"}
            ).status_code
            == 403
        )
        assert (
            member.post("/api/auth/invitations/preview", json={"token": token}).status_code == 404
        )
        assert (
            outsider.post(
                f"/api/workspace/members/{person['id']}/access", json={"enabled": False}
            ).status_code
            == 404
        )
        overview = admin.get("/api/workspace").json()
        assert token not in str(overview)
        assert overview["invitations"][0]["status"] == "accepted"
        assert any(event["action"] == "invite_accepted" for event in overview["audit"])
        assert len(outsider.get("/api/workspace").json()["members"]) == 1
    with database() as conn:
        assert (
            conn.execute("SELECT token_hash FROM workspace_invites").fetchone()["token_hash"]
            != token
        )


def test_enterprise_revokes_invites_and_offboards_sessions_and_tasks(database):
    with client() as admin, client() as member:
        admin_id = login(admin).get("/api/me").json()["id"]
        token = invite_member(admin)
        invite_id = admin.get("/api/workspace").json()["invitations"][0]["id"]
        assert admin.post(f"/api/workspace/invitations/{invite_id}/revoke").status_code == 204
        assert (
            member.post("/api/auth/invitations/preview", json={"token": token}).status_code == 404
        )
        person = accept_member(member, invite_member(admin))
        task_id = confirm(member, propose(member))
        route = f"/api/workspace/members/{person['id']}/access"
        assert (
            admin.post(
                f"/api/workspace/members/{admin_id}/access", json={"enabled": False}
            ).status_code
            == 409
        )
        assert admin.post(route, json={"enabled": False}).status_code == 204
        assert member.get("/api/me").status_code == 401
        assert (
            member.post(
                "/api/login", json={"email": person["email"], "password": WORK_PASSWORD}
            ).status_code
            == 401
        )
        assert admin.post(route, json={"enabled": True}).status_code == 204
        assert member.get("/api/me").status_code == 401
        assert (
            member.post(
                "/api/login", json={"email": person["email"], "password": WORK_PASSWORD}
            ).status_code
            == 200
        )
        assert member.get("/api/tasks").json()[0]["id"] == task_id
        assert member.get("/api/tasks").json()[0]["status"] == "cancelled"


def test_workspace_policy_forces_mock_without_affecting_other_companies(database, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "broken-provider")
    with client() as admin, client() as outsider:
        login(admin)
        login(outsider, "bruno@demo.local")
        assert (
            admin.post("/api/workspace/ai-policy", json={"allow_external_ai": False}).status_code
            == 204
        )
        assert admin.post("/api/integrations/test", json={"provider": "server"}).status_code == 403
        assert (
            admin.post(
                "/api/integrations/models", json={"provider": "gemini", "api_key": "fake-key"}
            ).status_code
            == 403
        )
        assert "FORM-102" in send(admin, CHECK)["content"]
        assert outsider.post("/api/chat", json={"content": CHECK}).status_code == 502
        assert admin.get("/api/workspace").json()["audit"][0]["action"] == "external_ai_disabled"


def test_operator_provisions_enterprise_when_demo_is_disabled(database, monkeypatch, capsys):
    from app.provision import main

    monkeypatch.setenv("DOT_DEMO_MODE", "0")
    monkeypatch.setattr("sys.argv", ["provision", "Empresa Piloto", "admin@empresa.local"])
    main()
    token = capsys.readouterr().out.strip().split("#convite=")[1]
    with client() as browser:
        assert browser.get("/api/auth/config").json() == {"demo": False, "registration": False, "local_registration": False, "signup_requests": True}
        assert (
            browser.post(
                "/api/login", json={"email": "ana@demo.local", "password": PASSWORD}
            ).status_code
            == 401
        )
        admin = accept_member(browser, token, "Operadora")
        assert admin["company"] == "Empresa Piloto" and admin["role"] == "admin"
        assert admin["allow_external_ai"] is True
        assert browser.get("/api/workspace").json()["name"] == "Empresa Piloto"


def test_compact_context_summarizes_and_advances_cutoff(database):
    with client() as browser:
        login(browser)
        assert browser.post("/api/chat", json={"content": "oi, tudo bem?"}).status_code == 204
        assert browser.post("/api/chat", json={"content": "e a loja, abre quando?"}).status_code == 204
        result = browser.post("/api/chat/compact", json={})
        assert result.status_code == 200, result.text
        body = result.json()
        assert body["compacted"] is True and body["messages"] >= 3
        # Só o aviso de compactação volta a contar depois do corte.
        assert body["context"]["used"] == 1
        with database() as conn:
            row = conn.execute(
                "SELECT context_summary, cleared_through_message_id FROM conversations LIMIT 1",
            ).fetchone()
        assert "Objetivo atual" in row["context_summary"]
        assert row["cleared_through_message_id"] > 0
        # Fato duradouro do resumo virou memória automática.
        contents = [item["content"] for item in browser.get("/api/memories").json()]
        assert "A loja abre às 9h" in contents
        # E a conversa continua do resumo, sem erro.
        assert browser.post("/api/chat", json={"content": "continua de onde paramos"}).status_code == 204
        # Compactar de novo sem nada novo não quebra.
        again = browser.post("/api/chat/compact", json={})
        assert again.status_code == 200


def test_bot_created_with_explicit_skills(database):
    with client() as browser:
        login(browser)
        created = browser.post("/api/bots", json={
            "name": "Montado à mão", "focus": "messages",
            "instructions": "Leia o WhatsApp e resuma quem chamou.",
            "skills": ["pesquisa-confiavel"],
        })
        assert created.status_code == 201, created.text
        bot = created.json()
        assert bot["skills"] == ["pesquisa-confiavel"]
        # A lista alimenta Configurar: sem o campo, a habilidade abria desmarcada e salvar apagava a escolha.
        listed = next(item for item in browser.get("/api/bots").json() if item["id"] == bot["id"])
        assert listed["skills"] == ["pesquisa-confiavel"]
        # A tela mostra só o que a pessoa escreveu; as skills ficam no texto guardado.
        assert bot["instructions"] == "Leia o WhatsApp e resuma quem chamou."
        stored = "SELECT instructions FROM bots WHERE id = %s"
        with database() as conn:
            text = conn.execute(stored, (bot["id"],)).fetchone()["instructions"]
        assert "pesquisa-confiavel" in text and "triagem-caixa-de-entrada" not in text
        # Salvar o texto limpo não perde a escolha.
        saved = browser.post(f"/api/bots/{bot['id']}", json={
            "name": "Montado à mão", "focus": "messages", "instructions": "Só resuma.", "skills": bot["skills"]})
        assert saved.json()["instructions"] == "Só resuma."
        with database() as conn:
            text = conn.execute(stored, (bot["id"],)).fetchone()["instructions"]
        assert text.startswith("Só resuma.") and "pesquisa-confiavel" in text
        assert browser.get("/api/skills").json()["skills"]
        invalid = browser.post("/api/bots", json={
            "name": "Inválido", "focus": "custom", "instructions": "faz algo",
            "skills": ["inventada"],
        })
        assert invalid.status_code == 422


def test_install_skill_on_existing_bot(database):
    with client() as browser:
        login(browser)
        created = browser.post("/api/bots", json={
            "name": "Triagem simples", "focus": "messages",
            "instructions": "Leia o WhatsApp e resuma quem chamou.",
        })
        assert created.status_code == 201, created.text
        bot_id = created.json()["id"]
        # A automática já embutiu a de triagem; a explícita nova entra na lista e no briefing.
        installed = browser.post(f"/api/bots/{bot_id}/skills", json={"skill_id": "pesquisa-confiavel"})
        assert installed.status_code == 200, installed.text
        body = installed.json()
        assert body["skills"] == ["pesquisa-confiavel"]
        assert body["instructions"] == "Leia o WhatsApp e resuma quem chamou."
        # Idempotente e universal recusada.
        again = browser.post(f"/api/bots/{bot_id}/skills", json={"skill_id": "pesquisa-confiavel"})
        assert again.json()["skills"] == ["pesquisa-confiavel"]
        assert browser.post(
            f"/api/bots/{bot_id}/skills", json={"skill_id": "verificacao-e-parada"},
        ).status_code == 422
        assert browser.post(
            f"/api/bots/{bot_id}/skills", json={"skill_id": "inventada"},
        ).status_code == 422


def test_hanni_suggests_private_specialist_and_creates_it_once(database):
    with client() as owner, client() as colleague:
        login(owner)
        accept_member(colleague, invite_member(owner))
        assert send(owner, HANNI_REQUEST)["bot_name"] == "ZaiZai"
        suggestion = owner.get("/api/chat").json()[-1]
        assert suggestion["kind"] == "bot_suggestion"
        assert suggestion["payload"]["action"] == "suggest_bot"
        assert owner.get("/api/bots").json() == []
        assert colleague.get("/api/chat").json() == []
        profile = {
            "name": "Especialista dos leads",
            "focus": "followup",
            "instructions": "Acompanhe as pendências do formulário.",
        }
        path = f"/api/bot-suggestions/{suggestion['id']}/create"
        assert colleague.post(path, json=profile).status_code == 404
        first = owner.post(path, json=profile)
        assert first.status_code == 201, first.text
        second = owner.post(path, json={**profile, "name": "Duplicado"})
        assert first.json()["id"] == second.json()["id"]
        assert len(owner.get("/api/bots").json()) == 1
        assert colleague.get("/api/bots").json() == []
        stored = next(
            message
            for message in owner.get("/api/chat").json()
            if message["kind"] == "bot_suggestion"
        )
        assert stored["payload"]["created_bot_id"] == first.json()["id"]
        # Pós-criação proativa: a conversa principal oferece os próximos passos em botões.
        announcement = owner.get("/api/chat").json()[-1]
        assert "foi criado" in announcement["content"]
        suggestions = announcement["payload"]["suggestions"]
        assert 1 <= len(suggestions) <= 3
        assert all(len(item) <= 80 for item in suggestions)


@pytest.fixture
def registration_mail(monkeypatch):
    for key, value in {
        "DOT_DEMO_MODE": "0",
        "DOT_SIGNUP_ENABLED": "1",
        "DOT_PUBLIC_URL": "https://dot.example.test",
        "COOKIE_SECURE": "1",
        "DOT_SMTP_HOST": "smtp.example.test",
        "DOT_SMTP_FROM": "dot@example.test",
    }.items():
        monkeypatch.setenv(key, value)

    messages = []
    monkeypatch.setattr(
        "app.api.send_registration_email",
        lambda settings, recipient, token: messages.append((settings.public_url, recipient, token)),
    )
    return messages


def test_public_registration_creates_workspace_and_team(database, registration_mail):
    from app.api import app

    with TestClient(app, headers=HEADERS, base_url="https://dot.example.test") as owner:
        assert owner.get("/api/auth/config").json() == {"demo": False, "registration": True, "local_registration": False, "signup_requests": True}
        response = owner.post(
            "/api/auth/registration/request", json={"email": "FUNDADOR@empresa.local"}
        )
        assert response.status_code == 202 and not response.content
        site, recipient, token = registration_mail[0]
        assert site == "https://dot.example.test" and recipient == "fundador@empresa.local"
        with database() as conn:
            row = conn.execute("SELECT token_hash, email FROM company_registrations").fetchone()
            assert row["email"] == recipient and row["token_hash"] != token
            assert (
                conn.execute("SELECT count(*) AS n FROM companies WHERE NOT is_demo").fetchone()[
                    "n"
                ]
                == 0
            )
        submitted = {"token": token, "company": "Acme", "name": "Alex", "password": WORK_PASSWORD}
        created = owner.post("/api/auth/registration/accept", json=submitted)
        assert created.status_code == 201, created.text
        assert created.json()["role"] == "admin" and created.json()["company"] == "Acme"
        assert created.json()["email"] == recipient and created.json()["allow_external_ai"] is True
        assert "Secure" in created.headers["set-cookie"]
        assert owner.get("/api/workspace").json()["members"][0]["email"] == recipient
        assert owner.post("/api/auth/registration/accept", json=submitted).status_code == 404

        duplicate = owner.post("/api/auth/registration/request", json={"email": recipient})
        assert duplicate.status_code == 202 and len(registration_mail) == 1
        teammate_invite = invite_member(owner, "equipe@empresa.local")

    with TestClient(app, headers=HEADERS, base_url="https://dot.example.test") as teammate:
        joined = accept_member(teammate, teammate_invite)
        assert joined["company"] == "Acme" and joined["role"] == "member"
        assert teammate.get("/api/workspace").status_code == 403


def test_registration_cooldown_expiry_and_rate_limit(database, registration_mail):
    with client() as browser:
        email = {"email": "cadastro@empresa.local"}
        for _ in range(3):
            assert browser.post("/api/auth/registration/request", json=email).status_code == 202
        assert len(registration_mail) == 1
        with database() as conn:
            conn.execute("UPDATE company_registrations SET expires_at = clock_timestamp()")
        stale = browser.post(
            "/api/auth/registration/accept",
            json={
                "token": registration_mail[0][2],
                "company": "Vencido",
                "name": "Pessoa",
                "password": WORK_PASSWORD,
            },
        )
        assert stale.status_code == 404
        for _ in range(17):
            assert (
                browser.post(
                    "/api/auth/registration/request", json={"email": "ana@demo.local"}
                ).status_code
                == 202
            )
        assert browser.post("/api/auth/registration/request", json=email).status_code == 429
        assert len(registration_mail) == 1


def test_registration_disabled_or_misconfigured_provisions_nothing(
    database, registration_mail, monkeypatch
):
    with client() as browser:
        payload = {"email": "fundador@empresa.local"}
        monkeypatch.setenv("DOT_SIGNUP_ENABLED", "0")
        assert browser.post("/api/auth/registration/request", json=payload).status_code == 404
        monkeypatch.setenv("DOT_SIGNUP_ENABLED", "1")
        monkeypatch.setenv("DOT_PUBLIC_URL", "http://dot.example.test")
        assert browser.post("/api/auth/registration/request", json=payload).status_code == 503
        assert registration_mail == []
    with database() as conn:
        assert conn.execute("SELECT count(*) AS n FROM company_registrations").fetchone()["n"] == 0


def test_local_signup_creates_first_workspace_only_and_requires_loopback(database, monkeypatch):
    monkeypatch.setenv("DOT_SIGNUP_ENABLED", "0")
    monkeypatch.delenv("DOT_LOCAL_SIGNUP", raising=False)
    registration = {
        "email": "first-admin@example.com",
        "name": "Primeira pessoa",
        "company": "Equipe Local",
        "password": "senha-de-teste-local",
    }
    path = "/api/auth/registration/local"
    headers = {"host": "127.0.0.1:8077"}
    with client() as browser:
        assert browser.post(path, json=registration, headers=headers).status_code == 404
        monkeypatch.setenv("DOT_LOCAL_SIGNUP", "1")
        assert browser.get("/api/auth/config").json()["local_registration"] is False
        assert browser.post(path, json=registration).status_code == 404
        assert browser.get("/api/auth/config", headers=headers).json()["local_registration"] is True
        response = browser.post(path, json=registration, headers=headers)
        assert response.status_code == 201, response.text
        assert response.json()["company"] == "Equipe Local"
        assert browser.get("/api/me").json()["role"] == "admin"
        assert browser.get("/api/auth/config", headers=headers).json()["local_registration"] is False
        second = {**registration, "email": "second-admin@example.com"}
        assert browser.post(path, json=second, headers=headers).status_code == 404
