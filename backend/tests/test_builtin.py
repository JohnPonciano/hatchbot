"""Ferramentas embutidas do Qwen: code interpreter, busca de imagens por texto e por foto."""

import io
import json

import pytest
from PIL import Image

from app.chat import write_file
from app.providers import (
    Builtin,
    BuiltinContext,
    ChatCompletionsProvider,
    ChatContext,
    ImageInput,
    MockProvider,
    ProviderError,
    Reply,
    daily_news_request,
    parse_decision,
    parse_responses,
    web_search_on,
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


def test_responses_catalog_matches_model_and_model_override(monkeypatch):
    omni = ChatCompletionsProvider(QWEN, "qwen3.8-omni-flash", "k")
    assert omni.builtin_tools() == ["web_search"]
    older = ChatCompletionsProvider(QWEN, "qwen3.6-27b", "k")
    assert older.builtin_tools() == []
    monkeypatch.setenv("LLM_TOOLS_MODEL", "qwen3.7-plus-2026-05-26")
    assert "image_search" in older.builtin_tools()
    plan = "https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1"
    # Token-plan só anuncia web_search (Responses); Chat Completions agent só nos modelos da doc.
    assert ChatCompletionsProvider(plan, "qwen3.8-max", "k").builtin_tools() == ["web_search"]
    assert web_search_on(plan, "qwen3.7-plus") is True
    assert web_search_on(plan, "qwen3.8-max") is False


def test_token_plan_web_search_uses_long_timeout(monkeypatch):
    seen = []

    def fake(_self, _path, _body, timeout):
        seen.append(timeout)
        return {"output": [
            {"type": "web_search_call", "action": {"type": "search", "sources": [
                {"type": "url", "url": "https://example.org/a"}]}},
            {"type": "message", "content": [{"type": "output_text", "text": "Resumo."}]},
        ]}

    monkeypatch.setattr(ChatCompletionsProvider, "request", fake)
    plan = "https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1"
    provider = ChatCompletionsProvider(plan, "qwen3.8-max", "k")
    result = provider.run_builtin(
        BuiltinContext(tool="web_search", task="Notícias de hoje.", message="Pesquise."))
    assert seen[0] >= 240
    assert result.sources[0].url == "https://example.org/a"


def test_run_builtin_calls_the_responses_api(monkeypatch):
    sent = []

    def fake(self, path, body, timeout):
        sent.append((path, body, timeout))
        return {"output": [
            {"type": "code_interpreter_call", "code": "print(2)", "status": "completed"},
            {"type": "message", "content": [{"type": "output_text", "text": "ok"}]},
        ]}

    monkeypatch.setattr(ChatCompletionsProvider, "request", fake)
    monkeypatch.setenv("LLM_TOOLS_MODEL", "qwen3.8-max")
    provider = ChatCompletionsProvider(QWEN, "qwen3.7-plus", "k")
    photo = ImageInput(name="a.png", mime="image/png", data="AAAA")

    provider.run_builtin(BuiltinContext(tool="image_search", task="origem", message="m", images=[photo]))
    path, body, timeout = sent[-1]
    assert path == "/responses" and timeout >= 180
    assert body["model"] == "qwen3.8-max" and body["tools"] == [{"type": "image_search"}]
    assert body["tool_choice"] == "required" and body["store"] is False
    assert body["input"][0]["content"][1] == {"type": "input_image", "image_url": "data:image/png;base64,AAAA"}
    assert json.loads(body["input"][0]["content"][0]["text"]) == {"task": "origem"}

    provider.run_builtin(BuiltinContext(tool="code_interpreter", task="soma", message="m", images=[photo]))
    content = sent[-1][1]["input"][0]["content"]
    assert len(content) == 1 and "soma" in content[0]["text"]
    assert sent[-1][1]["enable_thinking"] is True


def test_rejects_code_without_execution_and_reverse_search_without_image(monkeypatch):
    def fake(self, path, body, timeout):
        assert body["tools"] == [{"type": "code_interpreter"}]
        return {"output_text": "Eu rodei o código.", "output": [
            {"type": "code_interpreter_call", "status": "in_progress", "code": "print(2)"},
        ]}

    monkeypatch.setattr(ChatCompletionsProvider, "request", fake)
    provider = ChatCompletionsProvider(QWEN, "qwen3.7-plus", "k")
    with pytest.raises(ProviderError, match="não confirmou"):
        provider.run_builtin(BuiltinContext(tool="code_interpreter", task="soma", message="soma"))
    with pytest.raises(ProviderError, match="Envie uma foto"):
        provider.run_builtin(BuiltinContext(tool="image_search", task="origem", message="origem"))


def test_decide_tells_the_model_which_tools_exist(monkeypatch):
    seen = []

    def fake(self, system, text, images=None, kind="decide"):
        seen.append(json.loads(text))
        return '{"action":"builtin_tool","tool":"web_search_image","task":"Fotos de ipês"}'

    monkeypatch.setattr(ChatCompletionsProvider, "complete", fake)
    decision = ChatCompletionsProvider(QWEN, "qwen3.7-plus", "k").decide(
        ChatContext(history=[], recent_checks=[], message="me mostra fotos de ipê")
    )
    assert isinstance(decision, Builtin) and decision.tool == "web_search_image"
    assert set(seen[0]["builtin_tools"]) >= {"web_search", "code_interpreter", "web_search_image", "deep_research"}
    assert isinstance(parse_decision('{"action":"builtin_tool","tool":"code_interpreter","task":"x"}'), Builtin)


def test_native_catalog_delivers_guidance_for_model_and_context(monkeypatch):
    calls = []

    def request(self, path, body, timeout, **kwargs):
        assert path == "/chat/completions"
        calls.append({tool["function"]["name"]: tool["function"]["description"] for tool in body["tools"]})
        return {"choices": [{"message": {"content": "Ok"}}]}

    monkeypatch.setattr(ChatCompletionsProvider, "request", request)
    omni = ChatCompletionsProvider(QWEN, "qwen3.8-omni-flash", "k", native_tools=True)
    visual = ChatContext(history=[], recent_checks=[], message="Mostre fotos de ipês.")
    omni.decide(visual)
    assert "web_pesquisar" in calls[-1] and "imagens_buscar" not in calls[-1]
    monkeypatch.setenv("LLM_TOOLS_MODEL", "qwen3.7-plus")
    omni.decide(visual)
    assert "referências visuais" in calls[-1]["imagens_buscar"]
    assert "imagens_origem_da_foto" not in calls[-1]
    photo = ImageInput(name="a.png", mime="image/png", data="AAAA")
    omni.decide(visual.model_copy(update={"message": "De onde é essa foto?", "images": [photo]}))
    assert "foto anexada" in calls[-1]["imagens_origem_da_foto"]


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


@pytest.mark.parametrize("message", [
    "Me traz as notícias do dia",
    "Quais foram as principais notícias do Brasil hoje?",
    "Me traga as manchetes de hoje sem fotos",
])
def test_pedido_claro_de_noticias_pula_a_escolha_do_modelo(monkeypatch, message):
    provider = ChatCompletionsProvider(QWEN, "qwen3.7-plus", "", native_tools=True)

    def unexpected(*args):
        raise AssertionError("O pedido explícito já define a ferramenta de texto.")

    monkeypatch.setattr(ChatCompletionsProvider, "decide_native", unexpected)
    context = ChatContext(history=[], recent_checks=[], message=message, agent_mode=True)
    decision = provider.decide(context)
    assert isinstance(decision, Builtin) and decision.tool == "web_search"
    assert context.message in decision.task and "link direto" in decision.task


@pytest.mark.parametrize("message", [
    "Me mostra fotos das notícias do dia",
    "Me mande as notícias todo dia às 8h",
    "Traga as notícias de hoje e gere um arquivo PDF",
    "Me traz as notícias de hoje pelo WhatsApp",
    "Resume as notícias de hoje desta matéria https://example.org/mercado",
])
def test_regras_de_noticias_preservam_outros_tipos_de_pedido(message):
    context = ChatContext(history=[], recent_checks=[], message=message)
    assert not daily_news_request(context)


def test_busca_textual_usa_responses_e_descarta_imagens(monkeypatch):
    provider = ChatCompletionsProvider(QWEN, "qwen3.7-plus", "")

    def request(self, path, payload, timeout):
        assert path == "/responses" and payload["tools"] == [{"type": "web_search"}]
        return {"output": [
            {"type": "web_search_call", "action": {"sources": [
                {"title": "Jornal de exemplo", "url": "https://example.org/manchete"},
            ]}},
            {"type": "web_search_image_call", "output": [{"url": "https://example.org/imagem.png"}]},
            {"type": "message", "content": [
                {"type": "output_text", "text": "Manchete de exemplo. Resumo em texto."},
            ]},
        ]}

    monkeypatch.setattr(ChatCompletionsProvider, "request", request)
    result = provider.run_builtin(BuiltinContext(tool="web_search", task="Notícias", message="Notícias"))
    assert result.text == "Manchete de exemplo. Resumo em texto."
    assert [source.url for source in result.sources] == ["https://example.org/manchete"]
    assert not result.images


def test_busca_textual_preserva_fontes_no_modelo_com_compatibilidade_legada(monkeypatch):
    provider = ChatCompletionsProvider(QWEN, "qwen-plus", "")
    paths = []

    def request(self, path, payload, timeout):
        paths.append(path)
        assert payload["model"] == "qwen-plus" and payload["enable_search"] is True
        assert payload["search_options"]["enable_source"] is True
        return {
            "choices": [{"message": {"content": "Manchete de exemplo. Resumo."}}],
            "search_info": {"search_results": [{"title": "Jornal", "url": "https://example.org/manchete"}]},
        }

    monkeypatch.setattr(ChatCompletionsProvider, "request", request)
    result = provider.run_builtin(BuiltinContext(tool="web_search", task="Notícias", message="Notícias"))
    assert paths == ["/chat/completions"]
    assert [source.url for source in result.sources] == ["https://example.org/manchete"]


def test_busca_sem_fontes_confirmadas_recusa_resultado(monkeypatch):
    provider = ChatCompletionsProvider(QWEN, "qwen3.7-plus", "")

    def request(self, path, payload, timeout):
        if path == "/responses":
            return {"output_text": "Texto sem evidência de pesquisa."}
        return {"choices": [{"message": {"content": "Texto com link sem origem https://example.org"}}]}

    monkeypatch.setattr(ChatCompletionsProvider, "request", request)
    with pytest.raises(ProviderError, match="links de fontes"):
        provider.run_builtin(BuiltinContext(tool="web_search", task="Notícias", message="Notícias"))


@needs_database
def test_chat_search_web_and_thinking_apply_only_to_selected_turn(database, monkeypatch):  # noqa: F811
    seen = []

    def decide(self, context):
        seen.append((context.think_requested, context.think, context.tier, len(context.tool_results)))
        return Reply(text="Resposta de teste com os resultados disponíveis.")

    monkeypatch.setattr(MockProvider, "decide", decide)
    ana = login(client())
    assert ana.post("/api/chat", json={
        "content": "Preço do café", "search_web": True, "thinking": True,
    }).status_code == 204
    messages = ana.get("/api/chat").json()
    assert messages[-2]["payload"]["sources"]
    assert seen == [(True, True, None, 1)]
    assert ana.post("/api/chat", json={"content": "oi"}).status_code == 204
    assert seen[-1] == (False, False, "rapido", 0)


@needs_database
@pytest.mark.parametrize("with_file", [False, True])
def test_chat_offers_to_repeat_the_original_request_with_web_search(database, monkeypatch, with_file):  # noqa: F811
    question = "Qual é o preço do dólar hoje?"
    searches = []
    original_builtin = MockProvider.run_builtin

    def decide(self, context):
        if context.tool_results:
            return Reply(text="Conferi os dados com as fontes.")
        # Com anexo, o agente pode pedir confirmação explícita da busca.
        return Reply(text="Preciso consultar fontes atuais.", suggest_web_search=with_file)

    def search(self, context):
        searches.append(context)
        return original_builtin(self, context)

    monkeypatch.setattr(MockProvider, "decide", decide)
    monkeypatch.setattr(MockProvider, "run_builtin", search)
    ana = login(client())
    attachment = upload(ana).json() if with_file else None
    original = ana.post("/api/chat", json={
        "content": question, "attachment_ids": [attachment["id"]] if attachment else [],
    })
    assert original.status_code == 204
    question_message, offer = ana.get("/api/chat").json()
    assert offer["payload"]["web_search_message_id"] == question_message["id"]
    assert not searches
    request = {"content": "", "web_search_offer": offer["id"]}
    bruno = login(client(), "bruno@demo.local")
    assert bruno.post("/api/chat", json=request).status_code == 404
    replay = ana.post("/api/chat", json=request)
    assert replay.status_code == 204, replay.text
    assert len(searches) == 1 and searches[0].task == question
    assert [item.name for item in searches[0].attachments] == (["clientes.csv"] if attachment else [])
    messages = ana.get("/api/chat").json()
    assert messages[1]["payload"]["web_search_used"] is True
    assert messages[-2]["payload"]["sources"]
    assert messages[-1]["content"] == "Conferi os dados com as fontes."
    assert ana.post("/api/chat", json=request).status_code == 404
    assert len(searches) == 1


@needs_database
@pytest.mark.parametrize(("message", "supports", "asked"), [
    ("Qual a cotação do dólar hoje?", False, True),
    ("Explique dólar. Não use a internet.", True, True),
    ("Oi, tudo bem?", True, False),
])
def test_chat_does_not_offer_an_unavailable_or_unnecessary_search(database, monkeypatch, message, supports, asked):  # noqa: F811
    monkeypatch.setattr(MockProvider, "supports_web_search", lambda _self: supports)
    monkeypatch.setattr(MockProvider, "decide", lambda _self, _context: Reply(
        text="Resposta curta.", suggest_web_search=asked,
    ))
    ana = login(client())
    assert ana.post("/api/chat", json={"content": message}).status_code == 204
    reply = ana.get("/api/chat").json()[-1]
    assert reply["content"] == "Resposta curta."
    assert "web_search_message_id" not in (reply["payload"] or {})
