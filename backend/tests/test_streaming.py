"""Streaming do reply: extração incremental do JSON e transmissão ao vivo."""

import json
import time

import httpx
import pytest

from app.providers import ChatCompletionsProvider, Reply, partial_reply_text, read_stream
from tests.test_flow import client, login, pytestmark  # noqa: F401


def test_partial_reply_waits_for_the_reply_action():
    assert partial_reply_text('{"action":"check_missing_leads"}') == ""
    assert partial_reply_text('{"action":"reply"') == ""
    assert partial_reply_text('{"action":"reply","text":"Oi') == "Oi"


def test_partial_reply_decodes_escapes_and_holds_surrogate_pairs():
    assert partial_reply_text('{"action":"reply","text":"Oi\\nTudo') == "Oi\nTudo"
    assert partial_reply_text('{"action":"reply","text":"aspa \\"aqui') == 'aspa "aqui'
    assert partial_reply_text('{"action":"reply","text":"\\u00e9') == "é"
    # Metade de um emoji ainda não chegou: segura o surrogate alto solto.
    assert partial_reply_text('{"action":"reply","text":"oi \\ud83d') == "oi "
    assert partial_reply_text('{"action":"reply","text":"oi \\ud83d\\ude00') == "oi 😀"


def test_partial_reply_stops_at_the_closing_quote():
    buffer = '{"action":"reply","text":"Oi!"}'
    assert partial_reply_text(buffer) == "Oi!"


def chunks(*payloads: dict) -> list[str]:
    return [f"data: {json.dumps(payload)}" for payload in payloads] + ["data: [DONE]"]


def test_read_stream_emits_reply_text_as_it_arrives():
    lines = chunks(
        {"choices": [{"delta": {"content": '{"action":"reply","text":"Olá! '}}]},
        {"choices": [{"delta": {"content": 'Tudo bem?"}'}}]},
        {"usage": {"prompt_tokens": 10, "completion_tokens": 5}},
    )
    sent: list[str] = []
    body = read_stream(iter(lines), sent.append)
    assert sent == ["Olá! ", "Tudo bem?"]
    assert body["choices"][0]["message"]["content"] == '{"action":"reply","text":"Olá! Tudo bem?"}'
    assert body["usage"]["completion_tokens"] == 5


def test_read_stream_emits_native_reply_tool_arguments():
    lines = chunks(
        {"choices": [{"delta": {"tool_calls": [
            {"index": 0, "id": "c1", "function": {"name": "reply", "arguments": '{"text":"Oi'}}
        ]}}]},
        {"choices": [{"delta": {"tool_calls": [
            {"index": 0, "function": {"arguments": '!"}'}}
        ]}}]},
    )
    sent: list[str] = []
    body = read_stream(iter(lines), sent.append)
    assert sent == ["Oi", "!"]
    assert body["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "reply"


def test_read_stream_respects_total_deadline():
    def slow_lines():
        yield 'data: {"choices":[{"delta":{"content":"pensando..."}}]}'
        time.sleep(0.05)
        yield "data: [DONE]"

    with pytest.raises(httpx.ReadTimeout):
        read_stream(slow_lines(), None, deadline=time.monotonic() + 0.01)


def test_read_stream_does_not_leak_other_actions():
    lines = chunks(
        {"choices": [{"delta": {"content": '{"action":"make_file","text":"segredo' }}]},
        {"choices": [{"delta": {"content": '"}'}}]},
    )
    sent: list[str] = []
    read_stream(iter(lines), sent.append)
    assert sent == []


def test_complete_with_emit_requests_streaming(monkeypatch):
    real = httpx.Client
    seen: list[dict] = []

    def handler(request):
        seen.append(json.loads(request.content))
        stream = (
            'data: {"choices":[{"delta":{"content":"{\\"action\\":\\"reply\\",\\"text\\":\\"Oi!\\"}"}}]}\n\n'
            'data: {"choices":[{"delta":{},"finish_reason":"stop"}],'
            '"usage":{"prompt_tokens":8,"completion_tokens":4}}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, text=stream, headers={"content-type": "text/event-stream"})

    monkeypatch.setattr(
        "app.providers.httpx.Client",
        lambda **options: real(transport=httpx.MockTransport(handler), **options),
    )
    provider = ChatCompletionsProvider("https://ia.example/v1", "demo-model", "synthetic-token")
    sent: list[str] = []
    answer = provider.complete("sistema", "oi", emit=sent.append)
    assert seen[0]["stream"] is True
    assert seen[0]["stream_options"] == {"include_usage": True}
    assert sent == ["Oi!"]
    assert json.loads(answer)["text"] == "Oi!"


def test_turn_streams_deltas_to_listeners(database, monkeypatch):
    class StreamingProvider:
        def decide(self, context):
            return Reply(text="Olá! Tudo bem?")

        def decide_streaming(self, context, emit):
            emit("Olá! ")
            emit("Tudo bem?")
            return Reply(text="Olá! Tudo bem?")

    monkeypatch.setattr(
        "app.api.workspace_provider",
        lambda owner, integration, allow: (lambda tier: StreamingProvider(), False),
    )
    with client() as browser:
        login(browser)
        with database() as listener:
            listener.autocommit = True
            listener.execute("LISTEN dot_events")
            assert browser.post("/api/chat", json={"content": "oi"}).status_code == 204
            events = [
                json.loads(note.payload) for note in listener.notifies(timeout=2, stop_after=10)
            ]
        assert browser.get("/api/chat").json()[-1]["content"] == "Olá! Tudo bem?"
    deltas = [event["text"] for event in events if event["type"] == "delta"]
    assert deltas == ["Olá! ", "Tudo bem?"]
    assert all(event["bot_id"] is None for event in events if event["type"] == "delta")
