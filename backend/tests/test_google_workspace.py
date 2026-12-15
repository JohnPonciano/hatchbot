import json
from uuid import uuid4

import httpx
import pytest

from app import google_plugins, google_workspace
from app.providers import ToolSpec


class Connection:
    """Primeira consulta: acesso do bot; segunda: a conexão Google."""

    def __init__(self, row):
        self.calls = 0
        self.row = row

    def execute(self, sql, args):
        self.calls += 1
        return self

    def fetchone(self):
        return {"ok": True} if self.calls == 1 else self.row


def names(row):
    return {spec.name for spec in google_plugins.specs(Connection(row), uuid4(), uuid4(), uuid4())}


def test_workspace_tools_follow_the_granted_permissions():
    workspace = set(google_workspace.TOOLS)
    files = {name for name in workspace if not name.startswith("tarefas_")}
    reads = {name for name, tool in google_workspace.TOOLS.items() if tool.read_only}
    # Conexão antiga só com Drive de leitura: Docs/Sheets/Slides para ler, sem Tarefas.
    old = names({"drive_enabled": True, "write_enabled": False, "tasks_enabled": False})
    assert old & workspace == files & reads
    # Conexão nova: tudo, e as alterações exigem aprovação.
    new = names({"drive_enabled": True, "write_enabled": True, "tasks_enabled": True})
    assert workspace <= new
    assert google_workspace.WRITE_TOOLS <= google_plugins.WRITE_TOOLS
    assert {"docs_substituir", "planilha_escrever", "tarefas_criar"} <= google_workspace.WRITE_TOOLS
    assert google_workspace.TASKS_SCOPE in google_plugins.SCOPES


@pytest.mark.parametrize(("name", "arguments", "ok"), [
    ("docs_ler", {"arquivo_id": "abc_DEF-123"}, True),
    ("docs_ler", {"arquivo_id": "../fora"}, False),
    ("docs_ler", {"arquivo_id": "abc123", "extra": 1}, False),
    ("planilha_ler", {"arquivo_id": "abc123", "intervalo": "Vendas!A1:B2"}, True),
    ("planilha_escrever", {"arquivo_id": "abc123", "intervalo": "A1", "valores": [["a", 1, True]]}, True),
    ("planilha_escrever", {"arquivo_id": "abc123", "intervalo": "A1", "valores": [[{"x": 1}]]}, False),
    ("planilha_escrever", {"arquivo_id": "abc123", "intervalo": "A1", "valores": []}, False),
    ("planilha_adicionar", {"arquivo_id": "abc123", "intervalo": "A1",
                            "valores": [["x"]] * (google_workspace.MAX_ROWS + 1)}, False),
    ("tarefas_criar", {"titulo": "Comprar pão", "data": "2026-12-20"}, True),
    ("tarefas_criar", {"titulo": "   "}, False),
    ("tarefas_criar", {"titulo": "x", "data": "amanhã"}, False),
    ("tarefas_listas", {}, True),
    ("tarefas_concluir", {}, False),
])
def test_workspace_arguments_are_validated(name, arguments, ok):
    assert google_plugins.drive_arguments(name, arguments) is ok


def mcp_reply(payload):
    return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {
        "content": [{"type": "text", "text": json.dumps(payload)}]}})


def test_docs_read_calls_official_mcp_with_bearer_and_returns_text():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return mcp_reply({"title": "Plano", "body": {"content": [
            {"paragraph": {"elements": [{"textRun": {"content": "Olá "}},
                                        {"textRun": {"content": "mundo\n"}}]}},
            {"table": {"tableRows": [{"tableCells": [{"content": [
                {"paragraph": {"elements": [{"textRun": {"content": "célula"}}]}}]}]}]}},
        ]}})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        text = google_workspace.call(client, "tok", "docs_ler", {"arquivo_id": "doc123"})
    assert seen["url"] == "https://docsmcp.googleapis.com/mcp/v1"
    assert seen["auth"] == "Bearer tok"
    assert seen["body"]["method"] == "tools/call"
    assert seen["body"]["params"] == {"name": "read_doc", "arguments": {"documentId": "doc123"}}
    assert text.startswith("Título: Plano")
    assert "Olá mundo" in text and "célula" in text


def test_write_requests_are_narrow():
    replace = google_workspace.TOOLS["docs_substituir"].request(
        {"arquivo_id": "d1", "procurar": "2025", "substituir": "2026"})
    assert replace == {"documentId": "d1", "requests": [{"replaceAllText": {
        "containsText": {"text": "2025", "matchCase": True}, "replaceText": "2026"}}]}
    task = google_workspace.TOOLS["tarefas_criar"].request({"titulo": "Pagar luz", "data": "2026-12-20"})
    assert task == {"title": "Pagar luz", "scheduledDate": "2026-12-20", "timeZone": "America/Sao_Paulo"}
    listing = google_workspace.TOOLS["tarefas_listar"].request({})
    assert listing["filter"] == {"state": "UNCOMPLETED"}


def test_disabled_service_and_tool_errors_become_clear_messages():
    def disabled(request):
        return httpx.Response(403, json={"error": {
            "message": "Google Docs MCP API has not been used in project 1 before or it is disabled."}})

    with httpx.Client(transport=httpx.MockTransport(disabled)) as client, \
            pytest.raises(google_workspace.WorkspaceError, match="não está ativado"):
        google_workspace.call(client, "tok", "docs_ler", {"arquivo_id": "doc123"})

    def failed(request):
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {
            "isError": True, "content": [{"type": "text", "text": "Requested entity was not found."}]}})

    with httpx.Client(transport=httpx.MockTransport(failed)) as client, \
            pytest.raises(google_workspace.WorkspaceError, match="not found"):
        google_workspace.call(client, "tok", "planilha_ler", {"arquivo_id": "abc123", "intervalo": "A1"})


def test_sse_reply_and_sheet_outline():
    body = {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json.dumps({
        "properties": {"title": "Vendas"},
        "sheets": [{"properties": {"title": "Jan", "gridProperties": {"rowCount": 10, "columnCount": 3}}}],
    })}]}}

    def handler(request):
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              text=f"event: message\ndata: {json.dumps(body)}\n\n")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        text = google_workspace.call(client, "tok", "planilha_abrir", {"arquivo_id": "abc123"})
    assert json.loads(text) == {"titulo": "Vendas", "abas": [{"aba": "Jan", "linhas": 10, "colunas": 3}]}


def test_run_routes_workspace_tools_through_the_plugin(monkeypatch):
    monkeypatch.setattr("app.google_plugins.specs", lambda *_args: [
        ToolSpec(server=google_plugins.SERVER, name="tarefas_listas", read_only=True,
                 description="", input_schema={})])
    monkeypatch.setattr("app.google_plugins._access_token", lambda *_args: "tok")
    real_client = httpx.Client

    def handler(request):
        assert request.url.host == "tasksmcp.googleapis.com"
        return mcp_reply({"taskLists": [{"id": "L1", "title": "Mercado"}]})

    monkeypatch.setattr("app.google_plugins.httpx.Client",
                        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    result = google_plugins.run(object(), uuid4(), uuid4(), uuid4(), "tarefas_listas", {})
    assert not result.error
    assert "Mercado" in result.result
    blocked = google_plugins.run(object(), uuid4(), uuid4(), uuid4(), "docs_ler", {"arquivo_id": "x12"})
    assert blocked.error


def test_workspace_tools_wait_behind_search_tools():
    from app import jobs

    deferred = [ToolSpec(server=google_plugins.SERVER, name=name, read_only=tool.read_only,
                         description=tool.description, input_schema=tool.schema)
                for name, tool in google_workspace.TOOLS.items()]
    found = jobs.search_specs(deferred, "planilha valores")
    assert found and found[0].name.startswith("planilha_")


def test_each_google_service_is_granted_per_bot(database):  # noqa: F811
    from uuid import UUID

    from tests.test_events import make_bot
    from tests.test_flow import client, login

    with client() as browser:
        login(browser)
        me = browser.get("/api/me").json()
        company, user = UUID(me["company_id"]), UUID(me["id"])
        bot = make_bot(browser, "Assistente")
        with database() as conn:
            conn.execute(
                """INSERT INTO google_connections
                   (company_id, user_id, email, access_token, refresh_token, expires_at,
                    drive_enabled, write_enabled, tasks_enabled)
                   VALUES (%s, %s, 'p@example.test', 'a', 'r', clock_timestamp() + interval '1 hour',
                           true, true, true)""",
                (company, user),
            )
            conn.commit()

        def tools():
            with database() as conn:
                return {google_plugins.TOOL_PRODUCTS[spec.name]
                        for spec in google_plugins.specs(conn, company, user, UUID(bot))}

        assert browser.post(f"/api/plugins/google/bots/{bot}",
                            json={"enabled": True, "product": "sheets"}).status_code == 204
        assert tools() == {"sheets"}
        browser.post(f"/api/plugins/google/bots/{bot}", json={"enabled": True, "product": "tasks"})
        status = browser.get("/api/plugins/google").json()
        assert status["bot_products"] == {bot: ["sheets", "tasks"]}
        browser.post(f"/api/plugins/google/bots/{bot}", json={"enabled": False, "product": "sheets"})
        assert tools() == {"tasks"}
        # Sem serviço nenhum, a liberação some.
        browser.post(f"/api/plugins/google/bots/{bot}", json={"enabled": False, "product": "tasks"})
        assert browser.get("/api/plugins/google").json()["bot_ids"] == []
        # Sem product: todos, como antes.
        browser.post(f"/api/plugins/google/bots/{bot}", json={"enabled": True})
        assert tools() == set(google_plugins.PRODUCTS)
        assert browser.post(f"/api/plugins/google/bots/{bot}",
                            json={"enabled": True, "product": "fotos"}).status_code == 422
