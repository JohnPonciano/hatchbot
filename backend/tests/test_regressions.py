"""Regressões das correções já feitas: cada teste nomeia o bug que impede de voltar.

Rodam sem banco (só provider/agent puros). Complementam test_providers/test_agent_autonomy.
"""

import json

import httpx
import pytest

from app import agent
from app.chat import web_watch
from app.providers import (
    ChatCompletionsProvider,
    Click,
    Element,
    PageSnapshot,
    Reply,
    RoutineRequest,
    WatchRequest,
    ToolResult,
    Builtin,
    check_available,
    parse_decision,
    visible_builtins,
)
from tests.test_providers import CONTEXT, install_transport, real_provider


def _page(*elements: Element) -> PageSnapshot:
    return PageSnapshot(url="https://x.example/", title="t", text="", elements=list(elements))


def _el(index: int, tag: str, kind: str | None = None, label: str = "") -> Element:
    return Element(index=index, tag=tag, kind=kind, label=label)


# --- Bug: controles de ação não classificados bypassavam confirmação (clique real aceitava termo) ---
@pytest.mark.parametrize("label,tag,kind", [
    ("Aceitar termos", "button", "button"),
    ("Salvar", "button", None),
    ("Submit", "input", "submit"),
    ("Continuar", "div", "button"),
    ("Enviar formulário", "div", "submit"),
])
def test_regression_action_controls_require_confirmation(label, tag, kind):
    assert not agent.reads(Click(do="click", index=1), _page(_el(1, tag, kind, label)))


def test_regression_read_navigation_stays_autonomous():
    for tag, kind in (("a", None), ("div", "listitem"), ("div", "tab"), ("div", None)):
        assert agent.reads(Click(do="click", index=1), _page(_el(1, tag, kind, "Abrir conversa")))


# --- Bug: RoutineRequest relaxado (default 1440, sem canonicalização) quebrava validação ---
@pytest.mark.parametrize("fields", [{}, {"interval_minutes": 5},
                                      {"interval_minutes": 60, "at": "08:00"},
                                      {"interval_minutes": 1440, "at": "08:90"}])
def test_regression_routine_rejects_incompatible_schedule(fields):
    with pytest.raises(ValueError):
        parse_decision(json.dumps({"action": "routine", "goal": "Resumo", **fields}))


def test_regression_routine_canonicalizes_without_changing_meaning():
    assert parse_decision(
        '{"action":"routine","goal":"Notícias","interval_minutes":"1440","at":"8:30"}'
    ) == RoutineRequest(goal="Notícias", interval_minutes=1440, at="08:30")


# --- Bug: atalho de manchetes atropelava o function calling nativo ---
def test_regression_native_function_call_wins_over_daily_news_shortcut(monkeypatch):
    def handler(request):
        call = {"name": "web_pesquisar", "arguments": '{"task":"Resumo com fontes"}'}
        return httpx.Response(200, json={"choices": [{"message": {"tool_calls": [{"function": call}]}}]})

    monkeypatch.setenv("LLM_BUILTIN_TOOLS", "1")
    install_transport(monkeypatch, handler)
    provider = ChatCompletionsProvider(
        "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "qwen-max", "t", native_tools=True)
    ctx = CONTEXT.model_copy(update={"message": "Quais são as notícias do dia?"})
    assert provider.decide(ctx) == Builtin(tool="web_search", task="Resumo com fontes")


# --- Bug: ferramenta que falhou continuava sendo oferecida ---
def test_regression_failed_builtin_is_not_offered_again():
    ctx = CONTEXT.model_copy(update={
        "builtin_tools": ["web_search", "code_interpreter"],
        "tool_results": [ToolResult(server="ZaiZai", tool="web_search",
                                    arguments={"task": "x"}, result="erro", error=True)],
    })
    assert "web_search" not in visible_builtins(ctx)
    assert "code_interpreter" in visible_builtins(ctx)


def test_regression_native_tools_do_not_advertise_unsupported_code(monkeypatch):
    monkeypatch.setattr("app.python_sandbox.runtime", lambda: None)
    provider = ChatCompletionsProvider(
        "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        "qwen3.8-omni-flash", "t", native_tools=True,
    )
    ctx = CONTEXT.model_copy(update={"message": "Calcule 2 + 2"})
    monkeypatch.setattr(ChatCompletionsProvider, "decide_native", lambda self, context, emit: context.builtin_tools)
    assert "code_interpreter" not in provider.decide(ctx)


@pytest.mark.parametrize("message", [
    "Fica de olho nas notícias a cada 5 minutos",
    "Fica de olho nas notícias a cada 8 dias",
    "Fica de olho nas notícias toda segunda-feira",
])
def test_regression_web_watch_rejects_unsupported_schedule(message):
    ctx = CONTEXT.model_copy(update={"message": message})
    decision = WatchRequest(source="outro", what="notícias", interval_minutes=5)
    assert isinstance(web_watch(decision, ctx), Reply)


def test_regression_web_watch_preserves_daily_clock():
    ctx = CONTEXT.model_copy(update={"message": "Fica de olho nas notícias todo dia às 8h"})
    decision = WatchRequest(source="outro", what="notícias", interval_minutes=5)
    routine = web_watch(decision, ctx)
    assert isinstance(routine, RoutineRequest)
    assert routine.interval_minutes == 1440 and routine.at == "08:00"


# --- Bug: conflito de frequência persistia como erro em vez de pergunta ---
def test_regression_persistent_schedule_conflict_becomes_question(monkeypatch):
    content = '{"action":"routine","goal":"Preços","interval_minutes":1440}'
    install_transport(monkeypatch, lambda r: httpx.Response(
        200, json={"choices": [{"message": {"content": content}}]}))
    ctx = CONTEXT.model_copy(update={"message": "Confere os preços a cada 2 horas"})
    decision = real_provider().decide(ctx)
    assert isinstance(decision, Reply) and "frequência" in decision.text


# --- Bug: streaming ligado mesmo sem emit (quebrava servidores sem SSE) ---
def test_regression_no_emit_means_no_stream(monkeypatch):
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"action":"reply","text":"Oi"}'}}]})

    install_transport(monkeypatch, handler)
    real_provider().decide(CONTEXT)
    assert not any(body.get("stream") for body in sent)


# --- Bug: check_available deixava repetir a mesma consulta ---
def test_regression_same_builtin_task_is_rejected():
    query = Builtin(tool="web_search", task="Notícias")
    ctx = CONTEXT.model_copy(update={
        "builtin_tools": ["web_search"],
        "tool_results": [ToolResult(server="ZaiZai", tool="web_search",
                                    arguments={"task": query.task}, result="ok")],
    })
    with pytest.raises(ValueError, match="Já consultou"):
        check_available(ctx, query)
