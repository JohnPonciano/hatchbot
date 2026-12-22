from contextlib import nullcontext
import os
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.test_flow import HEADERS, login

from app import google_plugins


def test_google_oauth_requires_complete_safe_configuration(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "http://example.org/api/plugins/google/callback")
    assert google_plugins.configuration() is None
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "https://example.org/elsewhere")
    assert google_plugins.configuration() is None
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "https://example.org/api/plugins/google/callback")
    assert google_plugins.configuration() == (
        "client", "secret", "https://example.org/api/plugins/google/callback",
    )


def test_google_start_uses_owner_state_and_read_only_scopes(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "https://example.org/api/plugins/google/callback")
    company, user = uuid4(), uuid4()

    class Connection:
        transaction = staticmethod(nullcontext)

        def execute(self, sql, args):
            assert "google_oauth_states" in sql
            assert args[1:] == (company, user, google_plugins.OAUTH_STATE_SECONDS, None, company, user)
            assert len(args[0]) == 64  # Hash, não o state bruto.

    url = google_plugins.start(Connection(), company, user)
    params = parse_qs(urlsplit(url).query)
    assert params["scope"][0].split() == list(google_plugins.SCOPES)
    assert params["access_type"] == ["offline"]
    assert params["redirect_uri"] == ["https://example.org/api/plugins/google/callback"]
    assert len(params["state"][0]) > 20


def test_google_start_per_service_requests_only_that_product_scopes(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "https://example.org/api/plugins/google/callback")

    class Connection:
        transaction = staticmethod(nullcontext)

        def execute(self, sql, args):
            assert "google_oauth_states" in sql

    for product, expected in (
            ("tasks", ["openid", "email", google_plugins.google_workspace.TASKS_SCOPE]),
            ("docs", ["openid", "email", google_plugins.DOCS_SCOPE]),
            ("gmail", ["openid", "email", google_plugins.GMAIL_MODIFY, google_plugins.GMAIL_COMPOSE])):
        url = google_plugins.start(Connection(), uuid4(), uuid4(), product)
        params = parse_qs(urlsplit(url).query)
        assert params["scope"][0].split() == expected, product
        assert params["include_granted_scopes"] == ["true"]


def test_google_callback_rejects_unknown_or_other_users_state(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "https://example.org/api/plugins/google/callback")

    class Connection:
        transaction = staticmethod(nullcontext)

        def execute(self, sql, args):
            assert "DELETE FROM google_oauth_states" in sql
            assert len(args) == 3
            return self

        def fetchone(self):
            return None

    with pytest.raises(google_plugins.GooglePluginError, match="expirada"):
        google_plugins.finish(Connection(), uuid4(), uuid4(), "unknown", "code")


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Requer PostgreSQL")
def test_google_return_with_callback_cookie_and_without_strict_session(database, monkeypatch, tmp_path):
    from app.api import app
    from app.secret_store import initialize_key

    origin = "https://dot.example.test"
    callback = "/api/plugins/google/callback"
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", origin + callback)
    monkeypatch.setenv("DOT_INTEGRATIONS_KEY_FILE", str(tmp_path / "integrations.key"))
    initialize_key()
    exchanges = []

    def google(request):
        if str(request.url) == google_plugins.TOKEN_URL:
            exchanges.append(request)
            assert parse_qs(request.content.decode())["code"] == ["fixture-code"]
            return httpx.Response(200, json={
                "access_token": "access", "refresh_token": "refresh", "scope": " ".join(google_plugins.SCOPES),
            })
        assert str(request.url) == google_plugins.USERINFO_URL
        return httpx.Response(200, json={"email": "conta@example.test"})

    monkeypatch.setattr(google_plugins, "httpx", SimpleNamespace(
        Client=lambda **kwargs: httpx.Client(transport=httpx.MockTransport(google), **kwargs),
        HTTPError=httpx.HTTPError,
    ))
    with TestClient(app, base_url=origin, headers=HEADERS, follow_redirects=False) as browser:
        login(browser)
        connect = browser.post("/api/plugins/google/connect", json={})
        assert connect.status_code == 200, connect.text
        state = parse_qs(urlsplit(connect.json()["url"]).query)["state"][0]
        cookie = connect.headers["set-cookie"]
        assert all(flag in cookie for flag in (
            "HttpOnly", "Secure", "SameSite=lax", "Max-Age=600", f"Path={callback}",
        ))
        params = {"state": state, "code": "fixture-code"}

        with TestClient(app, base_url=origin, follow_redirects=False) as anonymous:
            missing_session = anonymous.get(callback, params=params)
            assert missing_session.headers["location"] == "/?plugins=failed&reason=session"
            assert not exchanges

        # TestClient não aplica SameSite. Preserve só o cookie que o navegador envia no retorno.
        strict_session = browser.cookies.pop("dot_session")
        assert browser.get("/api/plugins/google").status_code == 401
        returned = browser.get(callback, params=params)
        assert returned.status_code == 303
        assert returned.headers["location"] == "/?plugins=connected"
        assert returned.headers["referrer-policy"] == "no-referrer"
        assert "Max-Age=0" in returned.headers["set-cookie"]
        assert "dot_google_callback" not in browser.cookies
        browser.cookies.set("dot_session", strict_session)
        assert browser.get("/api/plugins/google").json()["email"] == "conta@example.test"
        assert browser.get(callback, params=params).headers["location"] == "/?plugins=failed&reason=expired"
        assert len(exchanges) == 1


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Requer PostgreSQL")
def test_partial_google_grant_connects_with_only_the_accepted_services(database, monkeypatch, tmp_path):  # noqa: F811
    from app.api import app
    from app.secret_store import initialize_key

    origin = "https://dot.example.test"
    callback = "/api/plugins/google/callback"
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", origin + callback)
    monkeypatch.setenv("DOT_INTEGRATIONS_KEY_FILE", str(tmp_path / "integrations.key"))
    initialize_key()

    def google(request):
        if str(request.url) == google_plugins.TOKEN_URL:
            # A pessoa aceitou só Drive na tela do Google (sem Gmail/Agenda/Tarefas).
            return httpx.Response(200, json={
                "access_token": "access", "refresh_token": "refresh",
                "scope": "openid email https://www.googleapis.com/auth/drive",
            })
        return httpx.Response(200, json={"email": "conta@example.test"})

    monkeypatch.setattr(google_plugins, "httpx", SimpleNamespace(
        Client=lambda **kwargs: httpx.Client(transport=httpx.MockTransport(google), **kwargs),
        HTTPError=httpx.HTTPError,
    ))
    with TestClient(app, base_url=origin, headers=HEADERS, follow_redirects=False) as browser:
        login(browser)
        connect = browser.post("/api/plugins/google/connect", json={})
        assert connect.status_code == 200, connect.text
        state = parse_qs(urlsplit(connect.json()["url"]).query)["state"][0]
        returned = browser.get(callback, params={"state": state, "code": "fixture-code"})
        assert returned.headers["location"] == "/?plugins=connected"
        status = browser.get("/api/plugins/google").json()
        assert status["connected"] is True
        assert status["drive_enabled"] is True
        assert status["write_enabled"] is False
        assert status["tasks_enabled"] is False


def test_drive_search_is_bounded_and_escapes_the_user_query():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"files": [{"id": "abc123", "name": "Plano"}],
                                          "nextPageToken": "more"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        found = google_plugins._drive_search(client, {"Authorization": "Bearer token"}, "O'Neil\\ plan")
    assert "abc123" in found and '"has_more": true' in found
    params = parse_qs(seen[0].url.query.decode())
    assert params["q"] == ["trashed = false and (name contains 'O\\'Neil\\\\ plan' "
                           "or fullText contains 'O\\'Neil\\\\ plan')"]
    assert params["pageSize"] == ["20"]


def test_drive_reads_google_doc_as_text_and_rejects_oversized_file():
    def handler(request):
        if request.url.path.endswith("/export"):
            assert request.url.params["mimeType"] == "text/plain"
            return httpx.Response(200, content="Ata da reunião".encode())
        return httpx.Response(200, json={
            "id": "file123", "name": "Ata", "trashed": False,
            "mimeType": "application/vnd.google-apps.document",
            "webViewLink": "https://drive.google.com/file/d/file123/view",
        })

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = google_plugins._drive_read(client, {"Authorization": "Bearer token"}, "file123")
    assert "Ata da reunião" in result
    assert "drive.google.com" in result

    def large(request):
        return httpx.Response(200, json={"mimeType": "application/pdf", "size": 7_000_000})

    with httpx.Client(transport=httpx.MockTransport(large)) as client:
        with pytest.raises(google_plugins.GooglePluginError, match="6 MB"):
            google_plugins._drive_read(client, {}, "file123")


def test_drive_rejects_unlisted_ids_and_old_oauth_scopes(monkeypatch):
    assert not google_plugins.drive_arguments("drive_ler", {"file_id": "../../outside"})
    assert not google_plugins.drive_arguments("drive_buscar", {"query": "x", "extra": 1})
    assert google_plugins.DRIVE_SCOPE in google_plugins.SCOPES

    class Connection:
        transaction = staticmethod(nullcontext)

        def __init__(self, row):
            self.calls = 0
            self.row = row

        def execute(self, sql, args):
            self.calls += 1
            return self

        def fetchone(self):
            return {"ok": True} if self.calls == 1 else self.row

    from app import google_workspace

    def core(tools):
        return {tool.name for tool in tools if tool.name not in google_workspace.TOOLS}

    # Conexão antiga, só de leitura: nenhuma ferramenta de escrita aparece.
    tools = google_plugins.specs(
        Connection({"drive_enabled": True, "write_enabled": False}), uuid4(), uuid4(), uuid4())
    assert core(tools) == {
        "agenda_consultar", "email_consultar", "email_ler", "drive_buscar", "drive_ler",
    }
    # Conexão nova, com escopos completos: escrita aparece marcada como não somente leitura.
    tools = google_plugins.specs(
        Connection({"drive_enabled": True, "write_enabled": True}), uuid4(), uuid4(), uuid4())
    assert core(tools) == {
        "agenda_consultar", "email_consultar", "email_ler", "drive_buscar", "drive_ler",
        "email_rascunho", "email_organizar", "agenda_criar", "drive_editar", "drive_upload",
    }
    assert all(tool.read_only for tool in tools if tool.name in {
        "agenda_consultar", "email_consultar", "email_ler", "drive_buscar", "drive_ler"})
    assert all(not tool.read_only for tool in tools if tool.name in google_plugins.WRITE_TOOLS)


def test_write_arguments_are_validated():
    assert google_plugins.drive_arguments("email_rascunho", {
        "to": "pessoa@example.test", "subject": "Oi", "body": "Tudo bem?"})
    assert not google_plugins.drive_arguments("email_rascunho", {
        "to": "nao-e-email", "subject": "Oi", "body": "x"})
    assert not google_plugins.drive_arguments("email_rascunho", {
        "to": "pessoa@example.test", "subject": "Oi", "body": "x", "send": True})
    assert not google_plugins.drive_arguments("email_rascunho", {
        "to": "pessoa@example.test", "subject": "Oi\nBcc: x@example.test", "body": "x"})
    assert google_plugins.drive_arguments("email_organizar", {
        "message_id": "abc123", "action": "arquivar"})
    assert google_plugins.drive_arguments("email_organizar", {
        "message_id": "abc123", "action": "marcador", "label": "Clientes", "remove": True})
    assert not google_plugins.drive_arguments("email_organizar", {
        "message_id": "abc123", "action": "marcador"})
    assert not google_plugins.drive_arguments("email_organizar", {
        "message_id": "abc123", "action": "enviar"})
    assert google_plugins.drive_arguments("agenda_criar", {
        "summary": "Reunião", "start": "2026-12-14T10:00:00-03:00",
        "end": "2026-12-14T11:00:00-03:00"})
    assert not google_plugins.drive_arguments("agenda_criar", {
        "summary": "Reunião", "start": "2026-12-14T11:00:00-03:00",
        "end": "2026-12-14T10:00:00-03:00"})
    assert not google_plugins.drive_arguments("agenda_criar", {
        "summary": "Reunião", "start": "2026-12-14T10:00:00", "end": "2026-12-14T11:00:00"})
    assert google_plugins.drive_arguments("drive_editar", {"file_id": "abc123", "content": "novo"})
    assert not google_plugins.drive_arguments("drive_editar", {"file_id": "../x", "content": "novo"})
    assert google_plugins.drive_arguments("drive_upload", {"name": "nota.txt", "content": "olá"})


def test_gmail_draft_is_created_but_never_sent():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"id": "draft1"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        out = google_plugins._gmail_draft(client, {}, "pessoa@example.test", "Assunto", "Corpo")
    assert "rascunho" in out and "não enviado" in out
    [request] = seen
    assert request.url.path.endswith("/drafts")
    assert "/send" not in request.url.path


def test_calendar_create_does_not_notify():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"id": "ev1", "htmlLink": "https://calendar.google.com/x"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        out = google_plugins._calendar_create(client, {}, {
            "summary": "Reunião", "start": "2026-12-14T10:00:00-03:00",
            "end": "2026-12-14T11:00:00-03:00"})
    assert "evento criado" in out
    [request] = seen
    assert request.method == "POST"
    assert request.url.params["sendUpdates"] == "none"


def test_drive_edit_rejects_google_docs_and_updates_text():
    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"id": "f1", "name": "nota.txt",
                                             "mimeType": "text/plain", "trashed": False})
        assert request.method == "PATCH"
        assert request.url.params["uploadType"] == "media"
        return httpx.Response(200, json={"id": "f1"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        out = google_plugins._drive_edit(client, {}, "f1", "novo conteúdo")
    assert "atualizado" in out

    def doc(request):
        return httpx.Response(200, json={"id": "f2", "mimeType": "application/vnd.google-apps.document",
                                         "trashed": False})

    with httpx.Client(transport=httpx.MockTransport(doc)) as client:
        with pytest.raises(google_plugins.GooglePluginError, match="texto"):
            google_plugins._drive_edit(client, {}, "f2", "x")


def test_email_consultar_includes_message_id(monkeypatch):
    from app.providers import ToolSpec

    monkeypatch.setattr(
        "app.google_plugins.specs",
        lambda *_args: [ToolSpec(server=google_plugins.SERVER, name="email_consultar",
                                 read_only=True, description="", input_schema={})],
    )
    monkeypatch.setattr("app.google_plugins._access_token", lambda *_args: "tok")

    def handler(request):
        if request.url.path.endswith("/messages/abc123"):
            return httpx.Response(200, json={
                "snippet": "resumo",
                "payload": {"headers": [
                    {"name": "Subject", "value": "Oi"},
                    {"name": "From", "value": "a@example.test"},
                    {"name": "Date", "value": "hoje"},
                ]},
            })
        return httpx.Response(200, json={"messages": [{"id": "abc123"}]})

    real_client = httpx.Client
    monkeypatch.setattr(
        "app.google_plugins.httpx.Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    result = google_plugins.run(SimpleNamespace(transaction=nullcontext), uuid4(), uuid4(), uuid4(), "email_consultar", {})
    assert not result.error
    assert '"id": "abc123"' in result.result


def test_google_write_waits_for_approval_then_runs(database, monkeypatch):  # noqa: F811
    from app import jobs
    from app.integrations import IntegrationOwner
    from app.providers import BotProfile, ToolResult, UseTool
    from tests.test_events import chat, make_bot
    from tests.test_flow import client, login

    with client() as browser:
        login(browser)
        me = browser.get("/api/me").json()
        company, user = UUID(me["company_id"]), UUID(me["id"])
        bot_id = UUID(make_bot(browser, "Assistente"))
        browser.post("/api/chat", json={"content": "oi", "bot_id": str(bot_id)})
        with database() as conn:
            conversation_id = conn.execute(
                "SELECT id FROM conversations WHERE bot_id = %s", (bot_id,)
            ).fetchone()["id"]
            conn.execute(
                """INSERT INTO google_connections
                   (company_id, user_id, email, access_token, refresh_token, expires_at,
                    drive_enabled, write_enabled)
                   VALUES (%s, %s, %s, %s, %s, clock_timestamp() + interval '1 hour', true, true)""",
                (company, user, "pessoa@example.test", "enc-access", "enc-refresh"),
            )
            conn.execute(
                "INSERT INTO google_bot_access (company_id, user_id, bot_id) VALUES (%s, %s, %s)",
                (company, user, bot_id),
            )
            profile = BotProfile(**{
                k: v for k, v in conn.execute(
                    "SELECT name, instructions, focus, tone, model_tier FROM bots WHERE id = %s",
                    (bot_id,),
                ).fetchone().items()
            })
            owner = IntegrationOwner(company, user)
            tools = jobs.chat_tools(conn, owner, True, conversation_id, {id(profile): bot_id})
            decision = UseTool(server=google_plugins.SERVER, tool="agenda_criar", arguments={
                "summary": "Reunião", "start": "2026-12-14T10:00:00-03:00",
                "end": "2026-12-14T11:00:00-03:00",
            }, why="criar evento")
            # Nada roda antes da aprovação: só um cartão de aprovação.
            assert tools.run(profile, decision, "Assistente") is None
            approval = conn.execute(
                "SELECT id, action, payload FROM approvals WHERE conversation_id = %s",
                (conversation_id,),
            ).fetchone()
            assert approval["action"] == "google_call"
            assert approval["payload"]["tool"] == "agenda_criar"

        decided = browser.post(
            f"/api/approvals/{approval['id']}/decide", json={"decision": "approve"}
        )
        assert decided.json()["status"] == "approved"

        ran = []

        def fake_run(_conn, _company, _user, _bot, name, arguments):
            ran.append((name, arguments))
            return ToolResult(server=google_plugins.SERVER, tool=name, arguments=arguments,
                              result='{"status": "evento criado"}')

        monkeypatch.setattr("app.google_plugins.run", fake_run)
        with database() as conn:
            assert jobs.process_one(conn)
        assert ran == [("agenda_criar", decision.arguments)]
        messages = chat(browser, str(bot_id))
        assert any(m.get("payload", {}).get("status") == "done" for m in messages if m.get("payload"))

        # Desligar a IA externa depois da aprovação cancela a próxima alteração antes do Google.
        with database() as conn:
            tools_again = jobs.chat_tools(conn, owner, True, conversation_id, {id(profile): bot_id})
            known = {
                row["id"] for row in conn.execute(
                    "SELECT id FROM approvals WHERE conversation_id = %s", (conversation_id,)
                ).fetchall()
            }
            assert tools_again.run(profile, decision, "Assistente") is None
            # approvals.id é UUID: a segunda é a que não estava no conjunto anterior.
            new_id = next(
                row["id"] for row in conn.execute(
                    "SELECT id FROM approvals WHERE conversation_id = %s", (conversation_id,)
                ).fetchall()
                if row["id"] not in known
            )
            second = {"id": new_id}
        # Com o lock do bot segurado, o worker de fundo não pega o job no meio do caminho:
        # a rechecagem é exercitada direto no executor, sem corrida.
        with database() as conn:
            conn.execute(
                "SELECT pg_advisory_lock(%s, hashtext(%s::text))",
                (jobs.BOT_JOB_LOCK, str(bot_id)),
            )
            assert browser.post(
                f"/api/approvals/{second['id']}/decide", json={"decision": "approve"}
            ).status_code == 200
            conn.execute(
                "UPDATE companies SET allow_external_ai = false WHERE id = %s", (company,)
            )
            conn.commit()
            job = conn.execute(
                """SELECT * FROM agent_jobs WHERE card_id =
                   (SELECT message_id FROM approvals WHERE id = %s)""",
                (second["id"],),
            ).fetchone()
            job["allow_external_ai"] = False
            jobs.run_google_tool(conn, job, owner, profile, lambda *_args: None, False)
            conn.commit()
        assert ran == [("agenda_criar", decision.arguments)]
        contents = [m["content"] for m in chat(browser, str(bot_id))]
        assert any("desligou as integrações externas" in c for c in contents), contents
