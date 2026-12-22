"""MCP: bots usam ferramentas de servidores externos; o que altera algo espera aprovação."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tests.test_events import chat, make_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

TOOLS = [
    {
        "name": "buscar_pedido",
        "description": "Mostra o status de um pedido.",
        "inputSchema": {"type": "object", "properties": {"pedido": {"type": "string"}}},
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "cancelar_pedido",
        "description": "Cancela um pedido.",
        "inputSchema": {"type": "object", "properties": {"pedido": {"type": "string"}}},
    },
    {"name": "nome com espaço", "description": "Nome inválido, deve ser ignorado."},
]


class FakeMcp(BaseHTTPRequestHandler):
    calls: list[tuple[str, dict]] = []
    token = "segredo"

    def log_message(self, *_):
        pass

    def reply(self, status, body=None, headers=None, sse=False):
        self.send_response(status)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        if body is None:
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        text = json.dumps(body)
        if sse:
            # Uma notificação antes da resposta, como servidores reais fazem.
            data = (
                'event: message\ndata: {"jsonrpc":"2.0","method":"notifications/progress"}\n\n'
                f"event: message\ndata: {text}\n\n"
            ).encode()
            self.send_header("Content-Type", "text/event-stream")
        else:
            data = text.encode()
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_DELETE(self):
        self.reply(204)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers.get("Authorization") != f"Bearer {self.token}":
            return self.reply(401, {"error": "unauthorized"})
        method = body.get("method")
        if "id" not in body:
            return self.reply(202)
        if method == "initialize":
            return self.reply(200, {"jsonrpc": "2.0", "id": body["id"], "result": {
                "protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                "serverInfo": {"name": "loja", "version": "1"},
            }}, {"Mcp-Session-Id": "sessao-1"})
        if self.headers.get("Mcp-Session-Id") != "sessao-1":
            return self.reply(400, {"error": "sem sessão"})
        if method == "tools/list":
            return self.reply(200, {"jsonrpc": "2.0", "id": body["id"], "result": {"tools": TOOLS}})
        if method == "tools/call":
            params = body["params"]
            FakeMcp.calls.append((params["name"], params["arguments"]))
            text = f"Pedido {params['arguments'].get('pedido')}: " + (
                "saiu para entrega" if params["name"] == "buscar_pedido" else "cancelado"
            )
            return self.reply(200, {"jsonrpc": "2.0", "id": body["id"], "result": {
                "content": [{"type": "text", "text": text}], "isError": False,
            }}, sse=True)
        return self.reply(200, {"jsonrpc": "2.0", "id": body["id"],
                                "error": {"code": -32601, "message": "método desconhecido"}})


@pytest.fixture
def server(monkeypatch, tmp_path):
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "127.0.0.1")
    from app.secret_store import initialize_key

    monkeypatch.setenv("DOT_INTEGRATIONS_KEY_FILE", str(tmp_path / "integration.key"))
    initialize_key()
    FakeMcp.calls = []
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), FakeMcp)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/mcp"
    httpd.shutdown()


def add_server(browser, url, token="segredo"):
    return browser.post("/api/mcp/servers", json={"name": "Loja", "url": url, "token": token})


def test_url_rules(monkeypatch):
    from app import mcp

    monkeypatch.delenv("MCP_ALLOWED_HOSTS", raising=False)
    for bad in ("http://exemplo.com/mcp", "https://localhost/mcp", "https://10.0.0.5/mcp",
                "https://127.0.0.1/mcp", "https://servidor/mcp", "https://user:x@exemplo.com/mcp",
                "file:///etc/passwd", "https://api.internal/mcp", "https://[::1]/mcp"):
        with pytest.raises(mcp.McpError):
            mcp.check_url(bad)
    assert not mcp.check_url("https://mcp.exemplo.com/mcp").internal
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "10.0.0.5")
    assert mcp.check_url("http://10.0.0.5:8080/mcp").internal

    # Um nome público que resolve para IP interno é recusado na hora de conectar.
    monkeypatch.setattr(mcp.socket, "getaddrinfo", lambda *_a, **_k: [(2, 1, 6, "", ("10.1.2.3", 443))])
    with pytest.raises(mcp.McpError, match="endereço público"):
        mcp.resolve_public("mcp.exemplo.com", 443)
    mixed = [(2, 1, 6, "", ("8.8.8.8", 443)), (2, 1, 6, "", ("192.168.0.1", 443))]
    monkeypatch.setattr(mcp.socket, "getaddrinfo", lambda *_a, **_k: mixed)
    with pytest.raises(mcp.McpError):
        mcp.resolve_public("mcp.exemplo.com", 443)


@needs_database
def test_bot_reads_with_tool_and_asks_before_changing(database, server):  # noqa: F811
    from app import jobs

    with client() as browser:
        login(browser)
        assert add_server(browser, server, "errado").status_code == 422
        created = add_server(browser, server)
        assert created.status_code == 201, created.text
        info = created.json()
        assert info["has_token"] and "segredo" not in created.text
        assert [(t["name"], t["read_only"]) for t in info["tools"]] == [
            ("buscar_pedido", True), ("cancelar_pedido", False)
        ]
        with database() as conn:
            stored = conn.execute("SELECT encrypted_token FROM mcp_servers").fetchone()
        assert stored["encrypted_token"] and "segredo" not in stored["encrypted_token"]

        bot_id = make_bot(browser, "Atendente")
        # Sem ligar o servidor, o bot não vê a ferramenta.
        browser.post("/api/chat", json={"content": "buscar_pedido pedido: 42", "bot_id": bot_id})
        assert FakeMcp.calls == []
        linked = browser.post(f"/api/bots/{bot_id}/mcp", json={"server_ids": [info["id"]]})
        assert linked.json()["server_ids"] == [info["id"]]

        # Leitura roda na hora e o bot responde com o resultado.
        sent = browser.post("/api/chat", json={"content": "buscar_pedido pedido: 42", "bot_id": bot_id})
        assert sent.status_code == 204, sent.text
        assert FakeMcp.calls == [("buscar_pedido", {"pedido": "42"})]
        messages = chat(browser, bot_id)
        card = next(m for m in messages if m["kind"] == "mcp")
        assert card["payload"]["status"] == "done"
        assert card["payload"]["result"] == "Pedido 42: saiu para entrega"
        assert "saiu para entrega" in messages[-1]["content"]

        # Ação com efeito: só um cartão de aprovação; nada roda antes do OK.
        browser.post("/api/chat", json={"content": "cancelar_pedido pedido: 7", "bot_id": bot_id})
        assert len(FakeMcp.calls) == 1
        approval = chat(browser, bot_id)[-1]
        assert approval["kind"] == "approval"
        assert approval["payload"]["action"] == "mcp_call"
        assert approval["payload"]["arguments"] == {"pedido": "7"}
        decided = browser.post(f"/api/approvals/{approval['approval_id']}/decide",
                               json={"decision": "approve"})
        assert decided.json()["status"] == "approved"
        assert len(FakeMcp.calls) == 1
        with database() as conn:
            assert jobs.process_one(conn)
        assert FakeMcp.calls[-1] == ("cancelar_pedido", {"pedido": "7"})
        messages = chat(browser, bot_id)
        approval = next(m for m in messages if m["id"] == approval["id"])
        assert approval["payload"]["status"] == "done"
        assert approval["payload"]["result"] == "Pedido 7: cancelado"
        assert "cancelado" in messages[-1]["content"]

        # Recusa não chama nada.
        browser.post("/api/chat", json={"content": "cancelar_pedido pedido: 8", "bot_id": bot_id})
        second = chat(browser, bot_id)[-1]
        browser.post(f"/api/approvals/{second['approval_id']}/decide", json={"decision": "reject"})
        with database() as conn:
            assert not jobs.process_one(conn)
        assert len(FakeMcp.calls) == 2
        assert "não usei cancelar_pedido" in chat(browser, bot_id)[-1]["content"]


@needs_database
def test_servers_stay_with_their_owner(database, server):  # noqa: F811
    with client() as ana:
        login(ana)
        info = add_server(ana, server).json()
        with client() as bruno:
            login(bruno, "bruno@demo.local")
            assert bruno.get("/api/mcp/servers").json() == []
            their_bot = make_bot(bruno, "Do Bruno")
            refused = bruno.post(f"/api/bots/{their_bot}/mcp", json={"server_ids": [info["id"]]})
            assert refused.status_code == 404
            assert bruno.post(f"/api/mcp/servers/{info['id']}/sync").status_code == 404
            assert bruno.delete(f"/api/mcp/servers/{info['id']}").status_code == 404
        # Editar sem mandar o token mantém o salvo; trocar a URL exige token de novo.
        kept = ana.post(f"/api/mcp/servers/{info['id']}", json={"name": "Loja 2", "url": server})
        assert kept.status_code == 200, kept.text
        assert kept.json()["has_token"] and kept.json()["name"] == "Loja 2"
        assert ana.delete(f"/api/mcp/servers/{info['id']}").status_code == 204
        assert ana.get("/api/mcp/servers").json() == []


@needs_database
def test_agent_installs_mcp_after_approval(database, monkeypatch):  # noqa: F811
    from app import mcp

    monkeypatch.setattr(mcp, "fetch_tools", lambda target, headers: TOOLS[:2])
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Atendente")
        sent = browser.post("/api/chat", json={
            "content": "instalar mcp https://loja.example.com/mcp", "bot_id": bot_id,
        })
        assert sent.status_code == 204, sent.text
        approval = chat(browser, bot_id)[-1]
        assert approval["kind"] == "approval"
        assert approval["payload"]["action"] == "install_mcp"
        assert approval["payload"]["name"] == "Loja"
        assert approval["payload"]["url"] == "https://loja.example.com/mcp"
        # Nada instalado antes do OK.
        assert browser.get("/api/mcp/servers").json() == []

        decided = browser.post(
            f"/api/approvals/{approval['approval_id']}/decide", json={"decision": "approve"},
        )
        assert decided.status_code == 200, decided.text
        servers = browser.get("/api/mcp/servers").json()
        assert len(servers) == 1
        assert servers[0]["name"] == "Loja"
        assert servers[0]["url"] == "https://loja.example.com/mcp"
        assert {t["name"] for t in servers[0]["tools"]} == {"buscar_pedido", "cancelar_pedido"}
        messages = chat(browser, bot_id)
        card = next(m for m in messages if m["id"] == approval["id"])
        assert card["payload"]["status"] == "done"
        assert "instalado" in messages[-1]["content"]

        # Recusar uma nova proposta não instala nada.
        browser.post("/api/chat", json={
            "content": "instala o mcp https://outra.example.com/mcp", "bot_id": bot_id,
        })
        second = chat(browser, bot_id)[-1]
        assert second["payload"]["action"] == "install_mcp"
        browser.post(f"/api/approvals/{second['approval_id']}/decide", json={"decision": "reject"})
        assert len(browser.get("/api/mcp/servers").json()) == 1
        assert "não instalei" in chat(browser, bot_id)[-1]["content"]


def test_sse_parser_picks_the_matching_response():
    from app.mcp import body_from_sse, result_text

    stream = (
        'data: {"jsonrpc":"2.0","method":"x"}\n\n'
        'data: {"jsonrpc":"2.0","id":9,"result":{"ok":1}}\n\n'
        'data: {"jsonrpc":"2.0","id":3,\ndata: "result":{"ok":2}}\n\n'
    )
    assert body_from_sse(stream, 3) == {"jsonrpc": "2.0", "id": 3, "result": {"ok": 2}}
    assert body_from_sse(stream, 4) is None
    assert result_text({"content": [{"type": "image", "data": "x"}]}) == "[imagem recebido]"
    assert result_text({"content": [], "structuredContent": {"a": 1}}) == '{"a": 1}'


@needs_database
def test_manual_list_never_touches_catalog_access(database):  # noqa: F811
    """A lista velha da tela não religa nem derruba uma ferramenta do catálogo."""
    ana = login(client())
    bot_id = make_bot(ana, "Atendente")
    with database() as conn:
        owner = conn.execute("SELECT company_id, user_id FROM bots WHERE id = %s", (bot_id,)).fetchone()
        manual, notion = [str(conn.execute(
            """INSERT INTO mcp_servers (company_id, user_id, name, url, app, tools)
               VALUES (%s, %s, %s, 'https://x.example/mcp', %s, '[]') RETURNING id""",
            (owner["company_id"], owner["user_id"], name, app)).fetchone()["id"])
            for name, app in (("Loja", None), ("Notion", "notion"))]

    def linked():
        return {item["id"] for item in ana.get("/api/mcp/servers").json() if bot_id in item["bot_ids"]}

    def save(*ids):
        reply = ana.post(f"/api/bots/{bot_id}/mcp", json={"server_ids": list(ids)})
        assert reply.status_code == 200, reply.text

    save(manual, notion)
    assert linked() == {manual}
    assert ana.post(f"/api/plugins/apps/notion/bots/{bot_id}", json={"enabled": True}).status_code == 204
    save()
    assert linked() == {notion}
