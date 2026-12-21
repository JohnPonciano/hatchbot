from contextlib import nullcontext
from types import SimpleNamespace
import json
from uuid import uuid4

import pytest

from app import google_plugins, google_workspace
from app.mcp import McpError
from app.providers import ToolSpec


class FakeSession:
    """Cliente MCP falso: registra alvo/cabeçalho/chamada e devolve a resposta roteirizada."""

    reply: dict = {}
    error: Exception | None = None
    seen: dict = {}

    def __init__(self, target, headers):
        FakeSession.seen = {"url": target.url, "host": target.host, "headers": headers}

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def call_raw(self, name, arguments):
        FakeSession.seen["call"] = (name, arguments)
        if FakeSession.error is not None:
            raise FakeSession.error
        return FakeSession.reply


def use_fake(monkeypatch, *, reply=None, error=None):
    FakeSession.reply = reply or {}
    FakeSession.error = error
    FakeSession.seen = {}
    monkeypatch.setattr(google_workspace, "Client", FakeSession)


class Connection:
    transaction = staticmethod(nullcontext)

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


def test_docs_read_calls_official_mcp_with_bearer_and_returns_text(monkeypatch):
    payload = {"title": "Plano", "body": {"content": [
        {"paragraph": {"elements": [{"textRun": {"content": "Olá "}},
                                    {"textRun": {"content": "mundo\n"}}]}},
        {"table": {"tableRows": [{"tableCells": [{"content": [
            {"paragraph": {"elements": [{"textRun": {"content": "célula"}}]}}]}]}]}},
    ]}}
    use_fake(monkeypatch, reply={"content": [{"type": "text", "text": json.dumps(payload)}]})

    text = google_workspace.call("tok", "docs_ler", {"arquivo_id": "doc123"})
    assert FakeSession.seen["url"] == "https://docsmcp.googleapis.com/mcp/v1"
    assert FakeSession.seen["headers"]["Authorization"] == "Bearer tok"
    assert FakeSession.seen["call"] == ("read_doc", {"documentId": "doc123"})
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


def test_disabled_service_and_tool_errors_become_clear_messages(monkeypatch):
    use_fake(monkeypatch, error=McpError(
        "O servidor MCP recusou o acesso (HTTP 403). Confira o token. "
        "Google Docs MCP API has not been used in project 1 before or it is disabled."))
    with pytest.raises(google_workspace.WorkspaceError, match="não está ativado"):
        google_workspace.call("tok", "docs_ler", {"arquivo_id": "doc123"})

    use_fake(monkeypatch, reply={"isError": True, "content": [
        {"type": "text", "text": "Requested entity was not found."}]})
    with pytest.raises(google_workspace.WorkspaceError, match="not found"):
        google_workspace.call("tok", "planilha_ler", {"arquivo_id": "abc123", "intervalo": "A1"})


def test_sheet_outline_shape(monkeypatch):
    payload = {"properties": {"title": "Vendas"}, "sheets": [
        {"properties": {"title": "Jan", "gridProperties": {"rowCount": 10, "columnCount": 3}}}]}
    use_fake(monkeypatch, reply={"content": [{"type": "text", "text": json.dumps(payload)}]})
    text = google_workspace.call("tok", "planilha_abrir", {"arquivo_id": "abc123"})
    assert json.loads(text) == {"titulo": "Vendas", "abas": [{"aba": "Jan", "linhas": 10, "colunas": 3}]}


def test_run_routes_workspace_tools_through_the_plugin(monkeypatch):
    monkeypatch.setattr("app.google_plugins.specs", lambda *_args: [
        ToolSpec(server=google_plugins.SERVER, name="tarefas_listas", read_only=True,
                 description="", input_schema={})])
    monkeypatch.setattr("app.google_plugins._access_token", lambda *_args: "tok")
    use_fake(monkeypatch, reply={"content": [{"type": "text", "text": json.dumps(
        {"taskLists": [{"id": "L1", "title": "Mercado"}]})}]})
    result = google_plugins.run(SimpleNamespace(transaction=nullcontext), uuid4(), uuid4(), uuid4(), "tarefas_listas", {})
    assert not result.error
    assert "Mercado" in result.result
    assert FakeSession.seen["host"] == "tasksmcp.googleapis.com"
    blocked = google_plugins.run(SimpleNamespace(transaction=nullcontext), uuid4(), uuid4(), uuid4(), "docs_ler", {"arquivo_id": "x12"})
    assert blocked.error


def test_availability_follows_each_service_grant():
    only_docs = google_plugins._availability(
        {"scopes": f"openid email {google_plugins.DOCS_SCOPE}"})
    assert only_docs == {"gmail": False, "agenda": False, "drive": False, "docs": True,
                         "sheets": False, "slides": False, "tasks": False}
    drive_covers_files = google_plugins._availability(
        {"scopes": f"openid email {google_plugins.DRIVE_SCOPE}"})
    assert drive_covers_files["docs"] and drive_covers_files["sheets"] and drive_covers_files["drive"]
    assert not drive_covers_files["tasks"]
    # Login só de Docs+Tarefas: as ferramentas dos dois aparecem, as outras não.
    row = {"scopes": (f"openid email {google_plugins.DOCS_SCOPE} "
                      f"{google_plugins.google_workspace.TASKS_SCOPE}"),
           "drive_enabled": False, "write_enabled": False, "tasks_enabled": False}
    scoped = names(row)
    assert {"docs_ler", "docs_substituir", "tarefas_listar", "tarefas_criar"} <= scoped
    assert not ({"drive_buscar", "planilha_ler", "email_consultar", "agenda_consultar"} & scoped)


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
