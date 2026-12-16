"""Cliente MCP padrão de mercado: handshake, sessão negociada, OAuth 401 e retry de sessão."""

import json

import httpx
import pytest

from app import mcp


def client_for(handler) -> mcp.Client:
    client = mcp.Client(mcp.Target("https://mcp.example.com/mcp", "mcp.example.com", True))
    client.http = httpx.Client(transport=httpx.MockTransport(handler), trust_env=False)
    return client


def _reply(request_id, result):
    return httpx.Response(200, json={"jsonrpc": "2.0", "id": request_id, "result": result})


def test_handshake_negotiates_version_and_sends_session():
    seen = {}

    def handler(request):
        body = json.loads(request.content or b"{}")
        method = body.get("method")
        if method == "initialize":
            return httpx.Response(200, headers={"mcp-session-id": "sess-1"}, json={
                "jsonrpc": "2.0", "id": body["id"], "result": {
                    "protocolVersion": "2025-03-26", "capabilities": {},
                    "serverInfo": {"name": "Fake", "version": "1"}}})
        if method == "notifications/initialized":
            return httpx.Response(202, content=b"")
        seen["session"] = request.headers.get("mcp-session-id")
        seen["version"] = request.headers.get("mcp-protocol-version")
        return _reply(body["id"], {"content": [{"type": "text", "text": "feito"}]})

    client = client_for(handler)
    client.initialize()
    text, is_error = client.call("qualquer", {})
    assert (text, is_error) == ("feito", False)
    assert seen["session"] == "sess-1"
    assert seen["version"] == "2025-03-26"
    assert client.protocol_version == "2025-03-26"


def test_401_with_www_authenticate_points_to_oauth_discovery():
    def handler(request):
        return httpx.Response(
            401, headers={"www-authenticate": 'Bearer resource_metadata='
                          '"https://mcp.example.com/.well-known/oauth-protected-resource"'},
            json={"error": {"message": "unauthorized"}})

    client = client_for(handler)
    with pytest.raises(mcp.McpError) as caught:
        client.initialize()
    message = str(caught.value)
    assert "exige login OAuth" in message
    assert "oauth-protected-resource" in message


def test_provider_error_detail_is_preserved():
    def handler(request):
        body = json.loads(request.content or b"{}")
        if body.get("method") == "initialize":
            return _reply(body["id"], {"protocolVersion": mcp.PROTOCOL_VERSION})
        if body.get("method") == "notifications/initialized":
            return httpx.Response(202, content=b"")
        return httpx.Response(403, json={"error": {
            "message": "Sheets MCP API has not been used in project 9 before or it is disabled."}})

    client = client_for(handler)
    client.initialize()
    with pytest.raises(mcp.McpError, match="has not been used"):
        client.call_raw("ler", {})


def test_expired_session_reinitializes_once_and_retries():
    state = {"initialize": 0, "call": 0}

    def handler(request):
        body = json.loads(request.content or b"{}")
        method = body.get("method")
        if method == "initialize":
            state["initialize"] += 1
            return httpx.Response(200, headers={"mcp-session-id": f"sess-{state['initialize']}"},
                                  json={"jsonrpc": "2.0", "id": body["id"], "result": {
                                      "protocolVersion": mcp.PROTOCOL_VERSION}})
        if method == "notifications/initialized":
            return httpx.Response(202, content=b"")
        state["call"] += 1
        if state["call"] == 1:
            return httpx.Response(404, content=b"")
        return _reply(body["id"], {"content": [{"type": "text", "text": "depois do retry"}]})

    client = client_for(handler)
    client.initialize()
    text, is_error = client.call("qualquer", {})
    assert text == "depois do retry" and not is_error
    assert state == {"initialize": 2, "call": 2}
