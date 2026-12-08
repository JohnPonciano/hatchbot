import json

import httpx
import pytest

from app.native_providers import list_models, native_provider
from app.providers import ChatContext, Check, ProviderError
from app.secret_store import decrypt_key, encrypt_key, initialize_key, key_path

CONTEXT = ChatContext(history=[], recent_checks=[], message="Tem lead fora do CRM?")
CHECK = '{"action":"check_missing_leads"}'


def use_transport(monkeypatch, handler):
    client = httpx.Client
    monkeypatch.setattr(
        "app.native_providers.httpx.Client",
        lambda **options: client(transport=httpx.MockTransport(handler), **options),
    )


@pytest.mark.parametrize(
    ("vendor", "host", "path", "header", "response"),
    [
        (
            "openai",
            "api.openai.com",
            "/v1/chat/completions",
            "authorization",
            {"choices": [{"message": {"content": CHECK}}]},
        ),
        (
            "xai",
            "api.x.ai",
            "/v1/chat/completions",
            "authorization",
            {"choices": [{"message": {"content": CHECK}}]},
        ),
        (
            "gemini",
            "generativelanguage.googleapis.com",
            "/v1beta/models/demo-model:generateContent",
            "x-goog-api-key",
            {"candidates": [{"content": {"parts": [{"text": CHECK}]}}]},
        ),
        (
            "anthropic",
            "api.anthropic.com",
            "/v1/messages",
            "x-api-key",
            {"content": [{"type": "text", "text": CHECK}]},
        ),
    ],
)
def test_native_generation_formats(monkeypatch, vendor, host, path, header, response):
    def handler(request):
        assert request.url.host == host and request.url.path == path
        assert "synthetic-token" in request.headers[header]
        payload = json.loads(request.content)
        assert "synthetic-token" not in request.content.decode()
        if vendor == "gemini":
            assert payload["generationConfig"]["responseMimeType"] == "application/json"
            assert (
                json.loads(payload["contents"][0]["parts"][0]["text"])["message"] == CONTEXT.message
            )
        else:
            assert payload["model"] == "demo-model"
            assert json.loads(payload["messages"][-1]["content"])["message"] == CONTEXT.message
        return httpx.Response(200, json=response)

    use_transport(monkeypatch, handler)
    assert native_provider(vendor, "demo-model", "synthetic-token").decide(CONTEXT) == Check()


def test_model_discovery_and_provider_errors(monkeypatch):
    def handler(request):
        if request.method == "GET":
            assert request.url.path == "/v1beta/models"
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/demo-text",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/demo-embedding",
                            "supportedGenerationMethods": ["embedContent"],
                        },
                    ]
                },
            )
        return httpx.Response(403, json={"private": "synthetic-token"})

    use_transport(monkeypatch, handler)
    assert list_models("gemini", "synthetic-token") == ["demo-text"]
    with pytest.raises(ProviderError, match="HTTP 403") as failed:
        native_provider("gemini", "demo-model", "synthetic-token").decide(CONTEXT)
    assert "synthetic-token" not in str(failed.value)


def test_encryption_key_initialization_and_owner_scope(monkeypatch, tmp_path):
    monkeypatch.setenv("DOT_INTEGRATIONS_KEY_FILE", str(tmp_path / "vault" / "integration.key"))
    initialize_key()
    original = key_path().read_bytes()
    initialize_key()
    assert key_path().read_bytes() == original
    encrypted = encrypt_key("company:owner:openai", "synthetic-token")
    assert "synthetic-token" not in encrypted
    assert decrypt_key("company:owner:openai", encrypted) == "synthetic-token"
    with pytest.raises(ProviderError, match="não pôde ser lida"):
        decrypt_key("company:other:openai", encrypted)
