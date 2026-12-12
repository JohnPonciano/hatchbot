import json

import httpx
import pytest

from app.providers import (
    Browse,
    Builtin,
    ChatCompletionsProvider,
    ChatContext,
    Check,
    MockProvider,
    ProviderError,
    Recall,
    Reply,
    RoutineRequest,
    Schedule,
    ToolResult,
    action_tools,
    check_available,
    configured_provider,
    parse_decision,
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
    assert seen["max_tokens"] == 3000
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


@pytest.mark.parametrize(("raw", "expected"), [
    ('{"action":"click","index":"3","reason":"abrir"}', {"do": "click", "index": 3}),
    ('```json\n{"do":"finish","result":"Achei o preço: R$ 10"}\n```', {"do": "done", "summary": "Achei o preço: R$ 10"}),
    ('Vou abrir: [{"do":"goto","url":"https://exemplo.com"}]', {"do": "navigate", "url": "https://exemplo.com"}),
    ('{"step":"scroll_up"}', {"do": "scroll", "direction": "up"}),
])
def test_browse_steps_tolerate_common_variations(raw, expected):
    from app.providers import parse_step

    assert parse_step(raw).model_dump(exclude_defaults=False) == parse_step(json.dumps(expected)).model_dump()


@pytest.mark.parametrize("raw", [
    '{"action":"respond","message":"Oi! Tudo certo."}',
    '{"text":"Oi! Tudo certo."}',
    '{"action":"reply","text":"Oi! Tudo certo.","reason":"saudação"}',
    'Oi! Tudo certo.',
])
def test_decisions_tolerate_common_variations(monkeypatch, raw):
    install_transport(monkeypatch, lambda request: httpx.Response(
        200, json={"choices": [{"message": {"content": raw}}]}))
    assert real_provider().decide(CONTEXT) == Reply(text="Oi! Tudo certo.")


def test_broken_answer_gets_one_retry_with_web_search_on_alibaba(monkeypatch):
    monkeypatch.delenv("LLM_WEB_SEARCH", raising=False)
    answers = iter(['{"action": "reply", "text": ', '{"action":"reply","text":"Dólar a R$ 5,40 (fonte: BCB)."}'])
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": next(answers)}}]})

    install_transport(monkeypatch, handler)
    provider = ChatCompletionsProvider("https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "qwen-plus", "k")
    assert provider.decide(CONTEXT) == Reply(text="Dólar a R$ 5,40 (fonte: BCB).")
    assert len(sent) == 2 and all(body["enable_search"] for body in sent)
    assert json.loads(sent[0]["messages"][1]["content"])["web_search"] is True
    assert "não era um objeto JSON válido" in sent[1]["messages"][1]["content"]


@pytest.mark.parametrize("fields", [
    {},
    {"interval_minutes": 5},
    {"interval_minutes": 60, "at": "08:00"},
    {"interval_minutes": 1440, "at": "08:90"},
])
def test_routine_requires_a_compatible_schedule(fields):
    with pytest.raises(ValueError):
        parse_decision(json.dumps({"action": "routine", "goal": "Resumo de notícias", **fields}))


def test_routine_canonicalizes_minutes_and_hours_without_changing_them():
    assert parse_decision(
        '{"action":"routine","goal":"Notícias","interval_minutes":"1440","at":"8:30"}'
    ) == RoutineRequest(goal="Notícias", interval_minutes=1440, at="08:30")


def test_retries_task_in_the_wrong_category_and_preserves_time(monkeypatch):
    answers = iter([
        {"action": "propose_recheck", "delay_minutes": 120},
        {"action": "routine", "goal": "Resumo de notícias", "interval_minutes": 1440, "at": "08:30"},
    ])
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(next(answers))}}]})

    install_transport(monkeypatch, handler)
    ctx = CONTEXT.model_copy(update={"message": "Todo dia às 8h30, me manda um resumo das notícias"})
    assert real_provider().decide(ctx) == RoutineRequest(goal="Resumo de notícias", interval_minutes=1440, at="08:30")
    assert "O pedido é recorrente" in sent[1]["messages"][1]["content"]


def test_wrong_frequency_after_retry_becomes_a_clarification(monkeypatch):
    content = '{"action":"routine","goal":"Conferir preços","interval_minutes":1440}'
    install_transport(monkeypatch, lambda request: httpx.Response(
        200, json={"choices": [{"message": {"content": content}}]},
    ))
    ctx = CONTEXT.model_copy(update={"message": "Confere os preços a cada 2 horas"})
    decision = real_provider().decide(ctx)
    assert isinstance(decision, Reply)
    assert "frequência" in decision.text


def test_qwen_chooses_text_search_from_native_functions(monkeypatch):
    def handler(request):
        payload = json.loads(request.content)
        functions = {tool["function"]["name"]: tool["function"] for tool in payload["tools"]}
        assert "web_pesquisar" in functions
        assert "codigo_rodar" not in functions  # qwen-max não executa código sem sandbox local
        assert {"builtin_tool", "imagens_buscar", "browse"}.isdisjoint(functions)
        assert payload["tool_choice"] == "auto"
        assert not payload.get("enable_search")
        call = {"name": "web_pesquisar", "arguments": '{"task":"Resumo de hoje com fontes"}'}
        return httpx.Response(200, json={"choices": [{"message": {"tool_calls": [{"function": call}]}}]})

    monkeypatch.setenv("LLM_BUILTIN_TOOLS", "1")
    install_transport(monkeypatch, handler)
    provider = ChatCompletionsProvider(
        "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "qwen-max", "test", native_tools=True,
    )
    ctx = CONTEXT.model_copy(update={"message": "Quais são as notícias do dia?"})
    assert provider.decide(ctx) == Builtin(tool="web_search", task="Resumo de hoje com fontes")


def test_streaming_rejection_retries_without_streaming(monkeypatch):
    def handler(request):
        if json.loads(request.content).get("stream"):
            return httpx.Response(400)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"action":"reply","text":"Oi!"}'}}]})

    install_transport(monkeypatch, handler)
    chunks = []
    assert real_provider().decide_streaming(CONTEXT, chunks.append) == Reply(text="Oi!")
    assert chunks == []


def test_tools_change_after_the_agent_receives_a_result():
    query = Builtin(tool="web_search", task="Notícias do dia")
    context = CONTEXT.model_copy(update={
        "builtin_tools": ["web_search", "code_interpreter"],
        "tool_results": [ToolResult(
            server="ZaiZai", tool="web_search", arguments={"task": query.task}, result="Fontes encontradas",
        )],
    })
    with pytest.raises(ValueError, match="Já consultou"):
        check_available(context, query)
    follow_up = Builtin(tool="web_search", task="Confirme a manchete com a fonte original")
    assert check_available(context, follow_up) == follow_up

    context.tool_results[0].error = True
    names = {tool["function"]["name"] for tool in action_tools(context)}
    assert "web_pesquisar" not in names
    assert "codigo_rodar" in names
