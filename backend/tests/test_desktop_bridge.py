"""O worker consulta a conexão real da API, sem inferir pelo heartbeat."""

import asyncio
from uuid import UUID

import httpx
from fastapi.testclient import TestClient

from app import desktop
from app.api import app


def test_worker_reads_capabilities_through_authenticated_bridge(monkeypatch):
    monkeypatch.setattr(desktop.hub, "_loop", None)
    monkeypatch.setenv("BROWSER_TOKEN", "test-internal-token")
    monkeypatch.setenv("DESKTOP_API_URL", "http://api:8000")
    client_class = httpx.Client

    def respond(request):
        assert str(request.url) == "http://api:8000/api/internal/desktop/status"
        assert request.headers["X-Browser-Token"] == "test-internal-token"
        return httpx.Response(200, json={"machines": {"pc": {"workspaceCount": 1}}})

    monkeypatch.setattr(desktop.httpx, "Client", lambda **kw: client_class(
        transport=httpx.MockTransport(respond), **kw))
    monkeypatch.setattr(desktop, "machine_for_owner", lambda _user_id: "pc")
    tools = {tool.name for tool in desktop.specs_for_owner(None)}
    assert {"computer_info", "fs_read", "fs_write"} <= tools
    assert "shell_exec" not in tools


def test_worker_fails_closed_when_bridge_is_unavailable(monkeypatch):
    monkeypatch.setattr(desktop.hub, "_loop", None)
    monkeypatch.setenv("BROWSER_TOKEN", "")
    assert desktop.machine_status(["pc"]) == {}


def test_status_endpoint_authenticates_and_excludes_paused_or_disconnected(monkeypatch):
    machine_id = "00000000-0000-0000-0000-000000000001"
    monkeypatch.setenv("BROWSER_TOKEN", "test-internal-token")
    monkeypatch.setattr(desktop.hub, "_connections", {machine_id: object()})
    monkeypatch.setattr(desktop.hub, "_capabilities", {machine_id: {"workspaceCount": 2}})
    client = TestClient(app, headers={"X-Dot-Request": "1"})
    url = "/api/internal/desktop/status"
    payload = {"machine_ids": [machine_id]}
    assert client.post(url, json=payload).status_code == 401
    headers = {"X-Browser-Token": "test-internal-token"}
    result = client.post(url, json=payload, headers=headers)
    assert result.status_code == 200
    assert result.json()["machines"][machine_id]["workspaceCount"] == 2
    desktop.hub._capabilities[machine_id]["paused"] = True
    assert client.post(url, json=payload, headers=headers).json() == {"machines": {}}
    desktop.hub._connections.clear()
    assert client.post(url, json=payload, headers=headers).json() == {"machines": {}}


def test_notification_skips_newer_offline_machine(monkeypatch):
    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def execute(self, *_args):
            return self

        def fetchall(self):
            return [{"id": "offline"}, {"id": "online"}]

    monkeypatch.setattr(desktop, "connect", Connection)
    monkeypatch.setattr(desktop.hub, "_loop", None)
    monkeypatch.setenv("BROWSER_TOKEN", "test-internal-token")
    client_class = httpx.Client

    def respond(request):
        if request.url.path.endswith("/status"):
            return httpx.Response(200, json={"machines": {"online": {}}})
        assert b'"machine_id":"online"' in request.content.replace(b" ", b"")
        return httpx.Response(200, json={"delivered": True})

    monkeypatch.setattr(desktop.httpx, "Client", lambda **kw: client_class(
        transport=httpx.MockTransport(respond), **kw))
    assert desktop.notify_owner_sync(None, {"title": "Concluído"})


def test_paused_stream_drops_input_and_requests_reconnect(monkeypatch):
    from app import browser

    paused = False
    sent = []
    closed = []

    class Socket:
        async def receive_text(self):
            nonlocal paused
            paused = True
            return '{"type":"click","x":1,"y":1}'

        async def send_text(self, _message):
            raise AssertionError("A tela pausada não deve transmitir.")

        async def close(self, code, reason):
            closed.append(code)

    async def notify(_machine, packet):
        sent.append(packet)

    async def authorized():
        return True

    monkeypatch.setattr(desktop.hub, "capabilities", lambda _id: {"paused": paused})
    monkeypatch.setattr(desktop.hub, "connected", lambda _id: True)
    monkeypatch.setattr(desktop.hub, "notify", notify)
    asyncio.run(browser.proxy_desktop(
        Socket(), UUID("00000000-0000-0000-0000-000000000001"), "pc", None, authorized))
    assert [packet["kind"] for packet in sent] == ["watch", "watch"]
    assert sent[-1]["on"] is False
    assert closed == [1012]


def test_cloud_stream_requests_reconnect_when_desktop_resumes(monkeypatch):
    from app import browser

    closed = []

    class Socket:
        async def receive_text(self):
            await asyncio.Event().wait()

        async def close(self, code, reason):
            closed.append(code)

    class Upstream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            pass

        def __aiter__(self):
            return self

        async def __anext__(self):
            await asyncio.Event().wait()

    async def resumed(_bot_id):
        return

    async def authorized():
        return True

    monkeypatch.setattr(browser, "_resolve", lambda _bot: ("http://browser", {}))
    monkeypatch.setattr(browser, "ws_connect", lambda *_a, **_kw: Upstream())
    monkeypatch.setattr(browser, "_wait_for_desktop_route", resumed)
    asyncio.run(browser.proxy(Socket(), UUID(
        "00000000-0000-0000-0000-000000000001"), None, authorized))
    assert closed == [1012]
