"""Ferramentas embutidas do Qwen: code interpreter, busca de imagens por texto e por foto."""

import io
import json

from PIL import Image

from app.chat import write_file
from app.providers import (
    Builtin,
    BuiltinContext,
    ChatCompletionsProvider,
    ChatContext,
    ImageInput,
    ProviderError,
    parse_decision,
    parse_responses,
)
from app.usage import read_tokens
from tests.test_agent import upload
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

QWEN = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"


def png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(out, "PNG")
    return out.getvalue()


def test_responses_output_becomes_text_code_and_images():
    result = parse_responses({"output": [
        {"type": "reasoning", "summary": []},
        {"type": "code_interpreter_call", "code": "print(1+1)", "container_id": "c1",
         "outputs": [{"type": "logs", "logs": "2"}]},
        {"type": "web_search_image_call", "status": "completed", "output": json.dumps([
            {"index": 1, "title": "Gato", "url": "https://img.example/gato.jpg"},
            {"index": 2, "title": "Repetida", "url": "https://img.example/gato.jpg"},
            {"index": 3, "title": "Sem https", "url": "javascript:alert(1)"},
        ])},
        {"type": "image_search_call", "output": {"results": [
            {"title": "Origem", "image_url": "https://cdn.example/a.png", "page_url": "https://site.example/post"},
        ]}},
        {"type": "message", "content": [{"type": "output_text", "text": "Deu 2."}]},
    ]})
    assert result.text == "Deu 2."
    assert [(run.code, run.output) for run in result.code] == [("print(1+1)", "2")]
    assert [(image.title, image.url, image.page) for image in result.images] == [
        ("Gato", "https://img.example/gato.jpg", ""),
        ("Origem", "https://cdn.example/a.png", "https://site.example/post"),
    ]


def test_empty_responses_output_is_an_error():
    try:
        parse_responses({"output": [{"type": "message", "content": []}]})
    except ProviderError:
        return
    raise AssertionError("esperava ProviderError")


def test_builtin_tools_only_on_alibaba_and_can_be_turned_off(monkeypatch):
    assert ChatCompletionsProvider(QWEN, "qwen3.8-max", "k").builtin_tools() == [
        "web_search", "code_interpreter", "web_search_image", "image_search",
    ]
    assert ChatCompletionsProvider("https://api.openai.com/v1", "m", "k").builtin_tools() == []
    monkeypatch.setenv("LLM_BUILTIN_TOOLS", "0")
    assert ChatCompletionsProvider(QWEN, "qwen3.8-max", "k").builtin_tools() == []


def test_run_builtin_calls_the_responses_api(monkeypatch):
    sent = []

    def fake(self, path, body, timeout):
        sent.append((path, body, timeout))
        return {"output": [{"type": "message", "content": [{"type": "output_text", "text": "ok"}]}]}

    monkeypatch.setattr(ChatCompletionsProvider, "request", fake)
    monkeypatch.setenv("LLM_TOOLS_MODEL", "qwen3.8-max")
    provider = ChatCompletionsProvider(QWEN, "qwen3.7-plus", "k")
    photo = ImageInput(name="a.png", mime="image/png", data="AAAA")

    provider.run_builtin(BuiltinContext(tool="image_search", task="origem", message="m", images=[photo]))
    path, body, timeout = sent[-1]
    assert path == "/responses" and timeout >= 180
    assert body["model"] == "qwen3.8-max" and body["tools"] == [{"type": "image_search"}]
    assert body["input"][0]["content"][1] == {"type": "input_image", "image_url": "data:image/png;base64,AAAA"}

    provider.run_builtin(BuiltinContext(tool="code_interpreter", task="soma", message="m", images=[photo]))
    content = sent[-1][1]["input"][0]["content"]
    assert len(content) == 1 and "soma" in content[0]["text"]


def test_decide_tells_the_model_which_tools_exist(monkeypatch):
    seen = []

    def fake(self, system, text, images=None, kind="decide"):
        seen.append(json.loads(text))
        return '{"action":"builtin_tool","tool":"web_search_image","task":"Fotos de ipês"}'

    monkeypatch.setattr(ChatCompletionsProvider, "complete", fake)
    decision = ChatCompletionsProvider(QWEN, "m", "k").decide(
        ChatContext(history=[], recent_checks=[], message="me mostra fotos de ipê")
    )
    assert isinstance(decision, Builtin) and decision.tool == "web_search_image"
    assert seen[0]["builtin_tools"] == ["web_search", "code_interpreter", "web_search_image", "image_search"]
    assert isinstance(parse_decision('{"action":"builtin_tool","tool":"code_interpreter","task":"x"}'), Builtin)


def test_tool_not_offered_or_missing_photo_answers_without_a_result(monkeypatch):
    class Never:
        def run_builtin(self, context):
            raise AssertionError("não devia chamar")

    context = ChatContext(history=[], recent_checks=[], message="m")
    asked = write_file(Never(), Builtin(tool="image_search", task="x"), context, None)
    assert isinstance(asked, str) and "foto" in asked

    other = ChatCompletionsProvider("https://api.openai.com/v1", "m", "k")
    refused = write_file(other, Builtin(tool="code_interpreter", task="x"), context, None)
    assert isinstance(refused, str) and "não está disponível" in refused


def test_responses_usage_is_counted():
    tokens = read_tokens("openai_compatible", {"usage": {
        "input_tokens": 120, "output_tokens": 30, "input_tokens_details": {"cached_tokens": 20},
    }})
    assert (tokens.tokens_in, tokens.tokens_out) == (120, 30)


@needs_database
def test_chat_shows_code_and_image_results(database):  # noqa: F811
    ana = login(client())
    assert ana.post("/api/chat", json={"content": "Calcula 10 + 20,5 pra mim"}).status_code == 204
    card, answer = ana.get("/api/chat").json()[-2:]
    # Loop de agente: o card mostra o código que rodou e o bot continua até responder.
    assert card["payload"]["builtin_tool"] == "code_interpreter"
    assert card["payload"]["step"] is True
    assert card["payload"]["code_runs"][0]["output"] == "30.5"
    assert "30.5" in answer["content"]
    assert answer["payload"]["suggestions"]

    assert ana.post("/api/chat", json={"content": "Busca imagens de ipê amarelo"}).status_code == 204
    card = ana.get("/api/chat").json()[-2]
    assert card["payload"]["builtin_tool"] == "web_search_image"
    assert len(card["payload"]["found_images"]) == 4

    photo = upload(ana, png(), "foto.png", "image/png").json()
    sent = ana.post("/api/chat", json={"content": "De onde é essa foto?", "attachment_ids": [photo["id"]]})
    assert sent.status_code == 204, sent.text
    card = ana.get("/api/chat").json()[-2]
    assert card["payload"]["builtin_tool"] == "image_search"
    assert card["payload"]["found_images"][0]["url"].startswith("https://")
