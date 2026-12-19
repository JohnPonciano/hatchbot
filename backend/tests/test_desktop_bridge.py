"""O worker consulta a conexão real da API, sem inferir pelo heartbeat."""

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
