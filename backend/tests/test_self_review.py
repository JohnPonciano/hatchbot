"""Auto-revisão: confere a entrega baseada em dados e regenera uma vez quando há falha."""

from app.providers import (
    REVIEW_PROMPT,
    ChatCompletionsProvider,
    ChatContext,
    ProviderError,
    Reply,
    ToolResult,
)


def make_context(tool_results=True):
    return ChatContext(
        history=[],
        recent_checks=[],
        message="Resume as notícias de hoje",
        tool_results=[
            ToolResult(server="ZaiZai", tool="web_search", result="Manchete A. Fonte: https://a.example")
        ] if tool_results else [],
    )


def make_provider():
    return ChatCompletionsProvider("https://ia.example/v1", "demo-model", "synthetic-token")


def test_review_regenerates_once_when_verdict_fails(monkeypatch):
    calls = []

    def fake(self, system, text, images=None, kind="decide", **kwargs):
        calls.append((system, kind, text))
        if system == REVIEW_PROMPT:
            return '{"ok":false,"problema":"faltou citar a fonte"}'
        if "Revise a entrega" in text:
            return '{"action":"reply","text":"Manchete A. Fonte: https://a.example"}'
        return '{"action":"reply","text":"Manchete A."}'

    monkeypatch.setattr(ChatCompletionsProvider, "complete", fake)
    decision = make_provider().decide(make_context())
    assert isinstance(decision, Reply)
    assert decision.text == "Manchete A. Fonte: https://a.example"
    assert sum(1 for system, _, _ in calls if system == REVIEW_PROMPT) == 1
    assert sum(1 for _, kind, _ in calls if kind == "triage") == 1


def test_review_ok_keeps_the_reply(monkeypatch):
    calls = []

    def fake(self, system, text, images=None, kind="decide", **kwargs):
        calls.append(system)
        if system == REVIEW_PROMPT:
            return '{"ok":true}'
        return '{"action":"reply","text":"Manchete A. Fonte: https://a.example"}'

    monkeypatch.setattr(ChatCompletionsProvider, "complete", fake)
    decision = make_provider().decide(make_context())
    assert decision.text == "Manchete A. Fonte: https://a.example"
    assert calls.count(REVIEW_PROMPT) == 1
    assert len(calls) == 2


def test_review_skips_without_tool_results(monkeypatch):
    calls = []

    def fake(self, system, text, images=None, kind="decide", **kwargs):
        calls.append(system)
        return '{"action":"reply","text":"Oi!"}'

    monkeypatch.setattr(ChatCompletionsProvider, "complete", fake)
    decision = make_provider().decide(make_context(tool_results=False))
    assert decision.text == "Oi!"
    assert REVIEW_PROMPT not in calls


def test_review_failure_never_blocks_the_reply(monkeypatch):
    def fake(self, system, text, images=None, kind="decide", **kwargs):
        if system == REVIEW_PROMPT:
            raise ProviderError("O provedor de IA retornou HTTP 429.")
        return '{"action":"reply","text":"Manchete A."}'

    monkeypatch.setattr(ChatCompletionsProvider, "complete", fake)
    decision = make_provider().decide(make_context())
    assert decision.text == "Manchete A."


def test_review_can_be_disabled(monkeypatch):
    monkeypatch.setenv("LLM_SELF_REVIEW", "0")
    calls = []

    def fake(self, system, text, images=None, kind="decide", **kwargs):
        calls.append(system)
        return '{"action":"reply","text":"Manchete A."}'

    monkeypatch.setattr(ChatCompletionsProvider, "complete", fake)
    make_provider().decide(make_context())
    assert REVIEW_PROMPT not in calls


def test_review_skips_routines(monkeypatch):
    calls = []

    def fake(self, system, text, images=None, kind="decide", **kwargs):
        calls.append(system)
        return '{"action":"reply","text":"Resumo da rotina."}'

    monkeypatch.setattr(ChatCompletionsProvider, "complete", fake)
    context = make_context()
    context = context.model_copy(update={"routine": True})
    make_provider().decide(context)
    assert REVIEW_PROMPT not in calls


def test_review_skips_python_artifacts(monkeypatch):
    calls = []

    def fake(self, system, text, images=None, kind="decide", **kwargs):
        calls.append(system)
        return '{"action":"reply","text":"O total é 16; entreguei o arquivo."}'

    monkeypatch.setattr(ChatCompletionsProvider, "complete", fake)
    context = make_context()
    context.tool_results = [
        ToolResult(server="ZaiZai", tool="code_interpreter", result="total.csv: 16")
    ]
    assert make_provider().decide(context).text.startswith("O total é 16")
    assert REVIEW_PROMPT not in calls
