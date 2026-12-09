import json

import httpx
import pytest

from app.local_providers import list_local_models, local_provider
from app.providers import ChatContext, Check, ProviderError, Reply, parse_decision
from app.usage import recording
from tests.test_flow import client, login, pytestmark  # noqa: F401

CONTEXT = ChatContext(history=[], recent_checks=[], message="Tem lead fora do CRM?")
CHECK = '{"action":"check_missing_leads"}'


def use_transport(monkeypatch, handler):
    real = httpx.Client
    seen: list[dict] = []

    def fake(**options):
        seen.append(options)
        return real(transport=httpx.MockTransport(handler), **options)

    monkeypatch.setattr("app.providers.httpx.Client", fake)
    monkeypatch.setattr("app.local_providers.httpx.Client", fake)
    return seen


def chat_reply(content, usage=None):
    body = {"choices": [{"message": {"content": content}}]}
    if usage:
        body["usage"] = usage
    return body


@pytest.mark.parametrize(
    "text",
    [
        CHECK,
        f"```json\n{CHECK}\n```",
        f"Claro! Aqui está a ação:\n{CHECK}\nQualquer coisa me avise.",
        f"  ```\n{CHECK}\n```  ",
    ],
)
def test_decisions_survive_local_model_formatting(text):
    assert isinstance(parse_decision(text), Check)


def test_parse_decision_still_rejects_garbage():
    with pytest.raises(ValueError):
        parse_decision("não sei responder")


@pytest.mark.parametrize(
    ("vendor", "env", "url"),
    [
        ("ollama", "OLLAMA_URL", "http://gpu-box:11434/v1"),
        ("lmstudio", "LMSTUDIO_URL", "http://studio.local:1234/v1/"),
    ],
)
def test_local_chat_uses_server_url_without_key(monkeypatch, vendor, env, url):
    monkeypatch.setenv(env, url)

    def handler(request):
        assert str(request.url) == url.rstrip("/") + "/chat/completions"
        assert "authorization" not in request.headers
        assert json.loads(request.content)["model"] == "qwen2.5:7b"
        return httpx.Response(
            200, json=chat_reply(CHECK, {"prompt_tokens": 900, "completion_tokens": 12})
        )

    seen = use_transport(monkeypatch, handler)
    with recording() as events:
        assert isinstance(local_provider(vendor, "qwen2.5:7b").decide(CONTEXT), Check)
    assert seen[0]["timeout"] >= 60  # modelo local tem mais tempo que uma API
    [event] = events
    assert (event.provider, event.tokens_in, event.tokens_out) == (vendor, 900, 12)


def test_unreachable_local_server_explains_what_to_check(monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://host.docker.internal:11434/v1")

    def handler(request):
        raise httpx.ConnectError("connection refused", request=request)

    use_transport(monkeypatch, handler)
    with pytest.raises(ProviderError, match="OLLAMA_HOST=0.0.0.0"):
        local_provider("ollama", "llama3.2").decide(CONTEXT)
    with pytest.raises(ProviderError, match="Não consegui falar com o Ollama"):
        list_local_models("ollama")


def test_invalid_local_url_is_a_configuration_error(monkeypatch):
    monkeypatch.setenv("LMSTUDIO_URL", "ftp://user:secret@studio/v1")
    with pytest.raises(ProviderError, match="LMSTUDIO_URL"):
        local_provider("lmstudio", "model")


def test_lists_installed_models(monkeypatch):
    def handler(request):
        assert request.url.path == "/v1/models"
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "qwen2.5:7b"},
                    {"id": "hf.co/org/modelo-gguf"},
                    {"id": "llama3.2"},
                    {"id": "bad id with spaces"},
                    {"name": "no-id"},
                ]
            },
        )

    use_transport(monkeypatch, handler)
    assert list_local_models("ollama") == ["hf.co/org/modelo-gguf", "llama3.2", "qwen2.5:7b"]


def test_local_ai_works_even_when_external_ai_is_disabled(database, monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://gpu-box:11434/v1")
    reply = json.dumps({"action": "reply", "text": "Oi! Respondendo direto do Ollama."})

    def handler(request):
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "llama3.2"}]})
        return httpx.Response(
            200, json=chat_reply(reply, {"prompt_tokens": 40, "completion_tokens": 9})
        )

    use_transport(monkeypatch, handler)
    with client() as admin:
        login(admin)
        policy = admin.post("/api/workspace/ai-policy", json={"allow_external_ai": False})
        assert policy.status_code == 204
        blocked = admin.post("/api/integrations", json={"provider": "openai", "model": "gpt"})
        assert blocked.status_code == 403
        models = admin.post("/api/integrations/models", json={"provider": "ollama"})
        assert models.json() == ["llama3.2"]
        saved = admin.post("/api/integrations", json={"provider": "ollama", "model": "llama3.2"})
        assert saved.json() == {
            "provider": "ollama",
            "model": "llama3.2",
            "model_fast": "",
            "model_advanced": "",
            "has_key": False,
            "local_endpoint": "",
        }
        assert (
            admin.post(
                "/api/integrations/test", json={"provider": "ollama", "model": "llama3.2"}
            ).status_code
            == 204
        )
        assert admin.post("/api/chat", json={"content": "oi"}).status_code == 204
        assert admin.get("/api/chat").json()[-1]["content"] == "Oi! Respondendo direto do Ollama."
        [row] = admin.get("/api/usage").json()["models"]
        assert (row["provider"], row["model"], row["tokens_in"]) == ("ollama", "llama3.2", 40)


def test_local_integration_rejects_invalid_model(database):
    with client() as browser:
        login(browser)
        response = browser.post("/api/integrations", json={"provider": "lmstudio", "model": "a b"})
        assert response.status_code == 422


def test_reply_parse_from_local_prose():
    decision = parse_decision('Resposta: {"action": "reply", "text": "Oi"}')
    assert isinstance(decision, Reply) and decision.text == "Oi"


def test_ollama_asks_for_json_and_lmstudio_does_not(monkeypatch):
    bodies: list[dict] = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=chat_reply(CHECK))

    use_transport(monkeypatch, handler)
    local_provider("ollama", "qwen2.5:7b").decide(CONTEXT)
    local_provider("lmstudio", "qwen2.5-7b").decide(CONTEXT)
    assert bodies[0]["response_format"] == {"type": "json_object"}
    assert "response_format" not in bodies[1]


def test_local_prose_becomes_a_plain_reply(monkeypatch):
    use_transport(monkeypatch, lambda request: httpx.Response(200, json=chat_reply("Oi! Tudo certo.")))
    decision = local_provider("ollama", "qwen2.5:3b").decide(CONTEXT)
    assert decision == Reply(text="Oi! Tudo certo.")


def test_local_broken_json_is_still_an_error(monkeypatch):
    use_transport(monkeypatch, lambda request: httpx.Response(200, json=chat_reply('{"action":')))
    with pytest.raises(ProviderError, match="fora do formato"):
        local_provider("ollama", "qwen2.5:3b").decide(CONTEXT)


def test_server_default_can_be_local_ollama(monkeypatch):
    from app.providers import configured_provider, server_ai_is_local

    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("LLM_MODEL", "qwen2.5:7b")
    # Ollama em outro computador, configurado no servidor.
    monkeypatch.setenv("OLLAMA_URL", "https://ollama.example.com/v1")

    def handler(request):
        assert request.url.host == "ollama.example.com"
        return httpx.Response(200, json=chat_reply(CHECK))

    use_transport(monkeypatch, handler)
    assert server_ai_is_local()
    assert isinstance(configured_provider().decide(CONTEXT), Check)


def test_old_docker_option_asks_to_reconfigure(monkeypatch):
    """A opção "Ollama no Docker do ZaiZai" saiu: conexões salvas com ela pedem nova configuração."""
    use_transport(monkeypatch, lambda request: pytest.fail("não deveria chamar a rede"))
    with pytest.raises(ProviderError, match="não roda mais dentro do ZaiZai"):
        list_local_models("ollama", "docker")
    with pytest.raises(ProviderError, match="não roda mais dentro do ZaiZai"):
        local_provider("ollama", "llama3.2", "docker")


def test_old_docker_url_on_server_asks_to_adjust(monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://ollama:11434/v1")
    with pytest.raises(ProviderError, match="Ajuste OLLAMA_URL"):
        local_provider("ollama", "llama3.2")


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://example.org:1234/v1",
        "http://169.254.169.254:1234/v1",
        "http://127.0.0.1:1234/v1",
        "http://192.168.1.51:1234/v1",
        "http://192.168.1.50:22",
        "http://192.168.1.50:1234/admin",
        "http://user:key@192.168.1.50:1234/",
        "http://192.168.1.50:1234/?query",
    ],
)
def test_custom_lan_destination_validation(monkeypatch, endpoint):
    monkeypatch.setenv("LOCAL_LLM_ALLOWED_HOSTS", "192.168.1.50")
    with pytest.raises(ProviderError):
        local_provider("lmstudio", "demo", endpoint)


def test_remote_lmstudio_connection_reuses_key_only_for_saved_endpoint(database, monkeypatch, tmp_path):
    from app.secret_store import initialize_key

    monkeypatch.setenv("DOT_INTEGRATIONS_KEY_FILE", str(tmp_path / "integration.key"))
    initialize_key()
    monkeypatch.setenv("LOCAL_LLM_ALLOWED_HOSTS", "192.168.1.50, 192.168.1.51")
    seen = []

    def handler(request):
        assert request.url.port == 1234
        seen.append((request.url.host, request.headers.get("authorization")))
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "studio-demo"}]})
        assert request.url.path == "/v1/chat/completions"
        return httpx.Response(200, json=chat_reply('{"action":"reply","text":"Oi do LM Studio."}'))

    use_transport(monkeypatch, handler)
    endpoint = {"provider": "lmstudio", "local_endpoint": "http://192.168.1.50"}
    model = {**endpoint, "model": "studio-demo"}
    with client() as browser:
        login(browser)
        response = browser.post("/api/integrations", json={**model, "api_key": "local-demo"})
        assert response.status_code == 200
        assert "local-demo" not in response.text
        assert response.json()["local_endpoint"] == "http://192.168.1.50:1234/v1"
        assert response.json()["has_key"]
        assert browser.post("/api/integrations/models", json=endpoint).json() == ["studio-demo"]
        assert browser.post("/api/integrations/test", json=model).status_code == 204
        assert browser.post("/api/chat", json={"content": "oi"}).status_code == 204
        changed = {**endpoint, "local_endpoint": "http://192.168.1.51:1234/v1"}
        assert browser.post("/api/integrations/models", json=changed).status_code == 200
        assert browser.post("/api/integrations", json={**model, "clear_api_key": True}).json()["has_key"] is False
        assert browser.post("/api/integrations/test", json=model).status_code == 204
        monkeypatch.delenv("LOCAL_LLM_ALLOWED_HOSTS")
        assert browser.post("/api/integrations/models", json=endpoint).status_code == 422
    assert seen == [
        ("192.168.1.50", "Bearer local-demo"),
        ("192.168.1.50", "Bearer local-demo"),
        ("192.168.1.50", "Bearer local-demo"),
        ("192.168.1.51", None),
        ("192.168.1.50", None),
    ]
