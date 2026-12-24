"""Catálogo de ferramentas: login no serviço, uso pelo bot, renovação e volta para a tarefa."""

import base64
import hashlib
import json
import threading
from dataclasses import replace
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs, parse_qsl, urlsplit
from uuid import UUID, uuid4

import pytest

from app import access, jobs, mcp, mcp_catalog, mcp_oauth
from app.integrations import IntegrationOwner
from app.providers import MockProvider, Reply, UseTool
from tests.test_access import ask, cards, decide, drain
from tests.test_agent import new_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark  # noqa: F401
from tests.test_mcp import FakeMcp

BASE = "http://127.0.0.1:9"


class FakeService(FakeMcp):
    """Servidor MCP que também faz o próprio login, como o do Notion."""

    base = ""
    methods = ["none"]
    registration = True
    issuer = ""
    registered: list[dict] = []
    codes: dict[str, dict] = {}
    valid: set[str] = set()
    refresh = ""
    exchanges: list[dict] = []
    lifetime = 3600
    slash = ""

    def do_GET(self):
        cls = FakeService
        if self.path == "/.well-known/oauth-protected-resource/mcp":
            return self.reply(200, {"resource": f"{cls.base}/mcp", "authorization_servers": [cls.base],
                                    "scopes_supported": ["read", "write"]})
        if self.path == "/.well-known/oauth-authorization-server" + cls.slash:
            return self.reply(200, {
                "issuer": cls.issuer or cls.base, "authorization_endpoint": f"{cls.base}/authorize?via=mcp",
                "token_endpoint": f"{cls.base}/token", "revocation_endpoint": f"{cls.base}/revoke",
                **({"registration_endpoint": f"{cls.base}/register"} if cls.registration else {}),
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": cls.methods,
                "authorization_response_iss_parameter_supported": True,
            })
        return self.reply(404, {})

    def do_POST(self):
        cls = FakeService
        if self.path == "/mcp":
            if self.headers.get("Authorization", "").removeprefix("Bearer ") not in cls.valid:
                self.rfile.read(int(self.headers["Content-Length"]))
                return self.reply(401, {}, {"WWW-Authenticate": 'Bearer resource_metadata="'
                                            f'{cls.base}/.well-known/oauth-protected-resource/mcp"'})
            FakeMcp.token = self.headers["Authorization"].removeprefix("Bearer ")
            return super().do_POST()
        raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
        if self.path == "/register":
            body = json.loads(raw)
            cls.registered.append(body)
            secret = {} if body["token_endpoint_auth_method"] == "none" else {"client_secret": "s:1/2"}
            return self.reply(201, {"client_id": f"zz-{len(cls.registered)}", **secret,
                                    "token_endpoint_auth_method": body["token_endpoint_auth_method"]})
        form = dict(parse_qsl(raw))
        if self.path == "/revoke":
            cls.valid.discard(form["token"])
            return self.reply(200, {})
        cls.exchanges.append({**form, "basic": self.headers.get("Authorization", "")})
        if form["grant_type"] == "authorization_code":
            asked = cls.codes.pop(form["code"], None)
            digest = hashlib.sha256(form["code_verifier"].encode()).digest()
            if not asked or asked["code_challenge"] != base64.urlsafe_b64encode(digest).rstrip(b"=").decode():
                return self.reply(400, {"error": "invalid_grant"})
        elif not cls.refresh or form["refresh_token"] != cls.refresh:
            return self.reply(400, {"error": "invalid_grant"})
        access_token = f"acesso-{uuid4().hex}"
        cls.valid, cls.refresh = {access_token}, f"renova-{uuid4().hex}"
        return self.reply(200, {"access_token": access_token, "token_type": "Bearer",
                                "expires_in": cls.lifetime, "refresh_token": cls.refresh})


@pytest.fixture
def service(monkeypatch, tmp_path):
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "127.0.0.1")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", f"{BASE}/api/plugins/google/callback")
    monkeypatch.setenv("DOT_INTEGRATIONS_KEY_FILE", str(tmp_path / "integration.key"))
    from app.secret_store import initialize_key

    initialize_key()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), FakeService)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    for key, value in {"base": base, "methods": ["none"], "registration": True, "issuer": "",
                       "registered": [], "codes": {}, "valid": set(), "refresh": "", "exchanges": [],
                       "lifetime": 3600, "slash": ""}.items():
        setattr(FakeService, key, value)
    FakeMcp.calls = []
    for app in ("notion", "stripe", "slack", "github"):
        monkeypatch.setitem(mcp_catalog.APPS, app, replace(mcp_catalog.APPS[app], url=f"{base}/mcp"))
    yield FakeService
    httpd.shutdown()
    FakeMcp.token = "segredo"


def begin(browser, app="notion", **body):
    response = browser.post(f"/api/plugins/apps/{app}/connect", json=body)
    assert response.status_code == 200, response.text
    return {key: values[0] for key, values in parse_qs(urlsplit(response.json()["url"]).query).items()}


def come_back(browser, service, asked, **changes):
    code = uuid4().hex
    service.codes[code] = asked
    params = {"state": asked["state"], "code": code, "iss": service.base, **changes}
    return browser.get("/api/plugins/apps/callback", params=params, follow_redirects=False)


def connect(browser, service, app="notion"):
    answer = come_back(browser, service, begin(browser, app))
    assert answer.headers["location"] == f"/?plugins=connected&app={app}", answer.headers["location"]


def app_view(browser, app="notion"):
    return next(item for item in browser.get("/api/plugins/apps").json() if item["id"] == app)


def owner(browser):
    me = browser.get("/api/me").json()
    return IntegrationOwner(UUID(me["company_id"]), UUID(me["id"]))


def test_login_registers_once_and_stores_the_tools(database, service):  # noqa: F811
    ana = login(client())
    asked = begin(ana)
    assert asked["via"] == "mcp" and asked["code_challenge_method"] == "S256"
    assert asked["resource"] == f"{service.base}/mcp" and asked["scope"] == "read write"
    assert asked["redirect_uri"] == f"{BASE}/api/plugins/apps/callback"
    assert come_back(ana, service, asked).headers["location"] == "/?plugins=connected&app=notion"
    server = app_view(ana)["server"]
    assert server["name"] == "Notion" and len(server["tools"]) == 2 and server["bot_ids"] == []
    assert service.exchanges[0]["resource"] == f"{service.base}/mcp"
    # Reconectar reaproveita o cadastro e a mesma conexão.
    connect(ana, service)
    assert len(service.registered) == 1 and app_view(ana)["server"]["id"] == server["id"]
    with database() as conn:
        row = conn.execute("SELECT encrypted_oauth, encrypted_token FROM mcp_servers").fetchone()
    assert "acesso-" not in row["encrypted_oauth"] and row["encrypted_token"] is None


def test_secret_goes_in_the_format_the_service_asks(database, service):  # noqa: F811
    service.methods = ["client_secret_basic"]
    ana = login(client())
    connect(ana, service)
    sent = service.exchanges[0]
    assert base64.b64decode(sent["basic"].removeprefix("Basic ")).decode() == "zz-1:s%3A1%2F2"
    assert "client_secret" not in sent and "client_id" not in sent


def test_return_is_single_use_and_checked(database, service):  # noqa: F811
    ana, bruno = login(client()), login(client(), "bruno@demo.local")
    asked = begin(ana)
    # Outra pessoa não conclui o login, nem com o link certo.
    assert "reason=expired" in come_back(bruno, service, asked).headers["location"]
    assert "reason=app" in come_back(ana, service, asked, iss="https://outro.example").headers["location"]
    assert "reason=expired" in come_back(ana, service, asked).headers["location"]
    asked = begin(ana)
    assert "reason=app" in come_back(ana, service, {**asked, "code_challenge": "x"}).headers["location"]
    denied = ana.get("/api/plugins/apps/callback", params={"error": "access_denied"}, follow_redirects=False)
    assert "reason=app-denied" in denied.headers["location"]
    assert app_view(ana)["server"] is None


def test_login_described_by_another_address_is_refused(database, service):  # noqa: F811
    service.issuer = "https://outro.example"
    assert login(client()).post("/api/plugins/apps/notion/connect", json={}).status_code == 422
    assert not service.registered


def test_expired_access_renews_once_and_revoked_asks_to_reconnect(database, service):  # noqa: F811
    ana = login(client())
    service.lifetime = 1  # guardado como o mínimo de 60 s, que já pede renovação
    connect(ana, service)
    who, server_id = owner(ana), app_view(ana)["server"]["id"]
    with database() as conn:
        row = conn.execute("SELECT * FROM mcp_servers").fetchone()
    conn.close()
    service.lifetime = 3600
    first = mcp.run(who, row, "buscar_pedido", {"pedido": "1"}, True)
    assert not first.error, first.result
    # O serviço derruba o acesso antes da hora: renova e repete, sem executar duas vezes.
    service.valid.clear()
    second = mcp.run(who, row, "cancelar_pedido", {"pedido": "2"}, True)
    assert not second.error and [name for name, _ in FakeMcp.calls] == ["buscar_pedido", "cancelar_pedido"]
    assert [item["grant_type"] for item in service.exchanges] == [
        "authorization_code", "refresh_token", "refresh_token"]
    service.valid.clear()
    service.refresh = ""
    third = mcp.run(who, row, "buscar_pedido", {"pedido": "3"}, True)
    assert third.error and "Conecte de novo" in third.result
    assert "Conecte de novo" in app_view(ana)["server"]["last_error"]
    assert app_view(ana)["server"]["id"] == server_id


def test_apps_that_need_setup_or_a_key(database, service, monkeypatch):  # noqa: F811
    ana = login(client())
    assert app_view(ana, "slack")["ready"] is False
    assert ana.post("/api/plugins/apps/slack/connect", json={}).status_code == 422
    monkeypatch.setenv("MCP_OAUTH_SLACK_CLIENT_ID", "meu-app")
    monkeypatch.setenv("MCP_OAUTH_SLACK_CLIENT_SECRET", "meu-segredo")
    service.methods = ["client_secret_post"]
    assert app_view(ana, "slack")["ready"] is True
    asked = begin(ana, "slack")
    assert asked["client_id"] == "meu-app" and not service.registered
    come_back(ana, service, asked)
    assert service.exchanges[0]["client_secret"] == "meu-segredo"
    # Serviço sem cadastro automático nunca vira erro 500.
    service.registration = False
    assert ana.post("/api/plugins/apps/notion/connect", json={}).status_code == 422
    # Chave colada é conferida antes de guardar.
    assert ana.post("/api/plugins/apps/github/token", json={"token": "chave-errada"}).status_code == 422
    assert app_view(ana, "github")["server"] is None
    service.valid.add("chave-certa")
    assert ana.post("/api/plugins/apps/github/token", json={"token": "chave-certa"}).status_code == 204
    assert app_view(ana, "github")["server"]["has_token"] is True
    assert ana.post("/api/plugins/apps/notion/token", json={"token": "chave-certa"}).status_code == 422


def test_owner_picks_bots_and_disconnects(database, service):  # noqa: F811
    ana, bruno = login(client()), login(client(), "bruno@demo.local")
    bot, other = new_bot(ana), new_bot(bruno)
    path = "/api/plugins/apps/notion"
    assert ana.post(f"{path}/bots/{bot}", json={"enabled": True}).status_code == 404
    connect(ana, service)
    assert ana.post(f"{path}/bots/{bot}", json={"enabled": True}).status_code == 204
    assert ana.post(f"{path}/bots/{other}", json={"enabled": True}).status_code == 404
    assert bruno.post(f"{path}/bots/{other}", json={"enabled": True}).status_code == 404
    assert app_view(ana)["server"]["bot_ids"] == [str(bot)] and app_view(bruno)["server"] is None
    # Editar à mão o servidor do catálogo trocaria o endereço de quem recebe o acesso.
    server = app_view(ana)["server"]["id"]
    assert ana.post(f"/api/mcp/servers/{server}", json={"name": "X", "url": f"{service.base}/mcp"}).status_code == 422
    assert ana.post(f"/api/mcp/servers/{server}/sync").status_code == 200
    assert bruno.delete(path).status_code == 404
    assert ana.delete(path).status_code == 204
    assert app_view(ana)["server"] is None


def test_chat_card_opens_the_login_and_the_task_continues(database, service, monkeypatch):  # noqa: F811
    def decide_(self, context):
        if context.bot is None:
            return Reply(text="Oi")
        if any(result.tool == access.TOOL and not result.error for result in context.tool_results):
            assert any(spec.server == "Notion" for spec in context.tools)
            return Reply(text="Achei a página.")
        return UseTool(server=access.SERVER, tool=access.TOOL,
                       arguments={"service": "app:notion", "why": "Para buscar a página"})

    monkeypatch.setattr(MockProvider, "decide", decide_)
    ana = login(client())
    bot = new_bot(ana)
    ask(ana, bot, "Acha a página de metas")
    drain(database)
    card = cards(ana, bot, "access_request")[-1]
    assert card["payload"]["service_name"] == "Notion"
    answer = decide(ana, card).json()
    assert answer["connect"] == "app:notion" and answer["status"] == "pending"
    asked = begin(ana, approval_id=card["approval_id"])
    assert come_back(ana, service, asked).headers["location"] == f"/?bot={bot}"
    drain(database)
    assert ana.get("/api/chat", params={"bot_id": bot}).json()[-1]["content"] == "Achei a página."
    assert app_view(ana)["server"]["bot_ids"] == [str(bot)]


@pytest.mark.parametrize("app,asks", [("notion", False), ("stripe", True)])
def test_money_apps_always_ask_even_with_autonomy(database, service, monkeypatch, app, asks):  # noqa: F811
    name = mcp_catalog.APPS[app].name

    def decide_(self, context):
        if context.bot is None or context.tool_results:
            return Reply(text="Feito.")
        return UseTool(server=name, tool="cancelar_pedido", arguments={"pedido": "7"})

    monkeypatch.setattr(MockProvider, "decide", decide_)
    ana = login(client())
    bot = new_bot(ana)
    connect(ana, service, app)
    assert ana.post(f"/api/plugins/apps/{app}/bots/{bot}", json={"enabled": True}).status_code == 204
    with database() as conn:
        conn.execute("UPDATE bots SET autonomy = 'full' WHERE id = %s", (bot,))
        conn.commit()
    ask(ana, bot, "Cancela o pedido 7")
    drain(database)
    assert bool(cards(ana, bot, "mcp_call")) is asks
    assert bool(FakeMcp.calls) is not asks


def test_login_address_published_with_a_final_slash(database, service):  # noqa: F811
    """A Omie redireciona o endereço do padrão para o mesmo com barra."""
    service.slash = "/"
    connect(login(client()), service)


def test_public_registration_document(database, service):  # noqa: F811
    document = client().get("/api/plugins/apps/client.json").json()
    assert document["client_id"] == f"{BASE}{mcp_oauth.CLIENT_PATH}"
    assert document["redirect_uris"] == [f"{BASE}{mcp_oauth.CALLBACK_PATH}"]


def test_catalog_is_consistent():
    assert all(app.url.startswith("https://") for app in mcp_catalog.APPS.values())
    assert len({app.name for app in mcp_catalog.APPS.values()}) == len(mcp_catalog.APPS)
    assert all(app.token_help for app in mcp_catalog.APPS.values() if app.login == "token")
    assert jobs.mcp_catalog.protected("stripe") and not jobs.mcp_catalog.protected(None)
