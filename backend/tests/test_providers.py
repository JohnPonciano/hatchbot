import json

import httpx
import pytest

from app.providers import (
    Browse,
    ChatCompletionsProvider,
    ChatContext,
    Check,
    MockProvider,
    ProviderError,
    Recall,
    Reply,
    Schedule,
    configured_provider,
)

CONTEXT = ChatContext(history=[], recent_checks=[], message="Tem lead fora do CRM?")


@pytest.mark.parametrize(
    ("text", "decision"),
    [
        ("Tem lead de formulário que não chegou no CRM?", Check()),
        ("Me avisa em dois minutos se ainda tem lead faltando.", Schedule(delay_minutes=2)),
        ("E o lead de antes?", Recall()),
    ],
)
def test_mock_demo(text, decision):
    assert MockProvider().decide(CONTEXT.model_copy(update={"message": text})) == decision


def test_default_stays_local(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.setenv("LLM_BASE_URL", "https://example.invalid/v1")
    assert isinstance(configured_provider(), MockProvider)
    assert isinstance(
        MockProvider().decide(CONTEXT.model_copy(update={"message": "Me avisa em zero minutos"})),
        Reply,
    )


def install_transport(monkeypatch, handler):
    client = httpx.Client
    monkeypatch.setattr(
        "app.providers.httpx.Client",
        lambda **options: client(transport=httpx.MockTransport(handler), **options),
    )


def test_chat_completions_format(monkeypatch):
    def handler(request):
        assert request.method == "POST"
        assert str(request.url) == "https://example.invalid/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-key"
        payload = json.loads(request.content)
        assert payload["model"] == "demo-model"
        assert json.loads(payload["messages"][1]["content"])["message"] == CONTEXT.message
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": '{"action":"check_missing_leads"}',
                        }
                    }
                ]
            },
        )

    install_transport(monkeypatch, handler)
    assert real_provider().decide(CONTEXT) == Check()


def real_provider():
    return ChatCompletionsProvider("https://example.invalid/v1", "demo-model", "test-key")


@pytest.mark.parametrize(
    ("status", "content", "message"),
    [
        (503, "", "HTTP 503"),
        (200, '{"action":"shell","command":"ls"}', "fora do formato"),
        (200, '{"action":"propose_recheck","delay_minutes":0}', "fora do formato"),
        (200, '{"action":"propose_recheck","delay_minutes":"2"}', "fora do formato"),
        (
            200,
            '{"action":"propose_recheck","delay_minutes":2,"user_id":"other"}',
            "fora do formato",
        ),
        (200, '{"action":"check_missing_leads","company_id":"other"}', "fora do formato"),
    ],
)
def test_provider_rejects_invalid_decisions_and_http_errors(monkeypatch, status, content, message):
    install_transport(
        monkeypatch,
        lambda request: httpx.Response(
            status, json={"choices": [{"message": {"content": content}}]}
        ),
    )
    with pytest.raises(ProviderError, match=message):
        real_provider().decide(CONTEXT)


@pytest.mark.parametrize(
    ("base_url", "thinking"),
    [
        ("https://dashscope-intl.aliyuncs.com/compatible-mode/v1", False),
        ("https://example.invalid/v1", None),
    ],
)
def test_calls_are_lean(monkeypatch, base_url, thinking):
    """Teto de saída, raciocínio desligado no Alibaba e contexto sem campos vazios."""
    monkeypatch.delenv("LLM_THINKING", raising=False)
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"action":"check_missing_leads"}'}}]})

    install_transport(monkeypatch, handler)
    ChatCompletionsProvider(base_url, "qwen-plus", "k").decide(CONTEXT)
    assert seen["max_tokens"] == 900
    assert seen.get("enable_thinking") is thinking
    sent = json.loads(seen["messages"][1]["content"])
    assert "plugins" not in sent and "agent_mode" not in sent and "tool_results" not in sent

    monkeypatch.setenv("LLM_THINKING", "1")
    seen.clear()
    ChatCompletionsProvider(base_url, "qwen-plus", "k").decide(CONTEXT)
    assert "enable_thinking" not in seen


@pytest.mark.parametrize(("text", "browses"), [("Oi!", False), ("Bom dia, tudo bem?", False), ("valeu", False),
                                               ("pesquisa café em Curitiba", True)])
def test_agent_mode_is_permission_not_obligation(text, browses):
    """Modo agente ligado por padrão: conversa à toa continua sendo só resposta."""
    decision = MockProvider().decide(CONTEXT.model_copy(update={"message": text, "agent_mode": True}))
    assert isinstance(decision, Browse) is browses
