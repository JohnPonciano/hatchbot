"""Leitura pública com respostas e resolução simuladas."""

import json
import socket

import httpx
import pytest
from pydantic import ValidationError

from app import public_pages
from app.providers import (
    Builtin,
    ChatCompletionsProvider,
    ChatContext,
    ReadPage,
    ToolSpec,
    UseTool,
    action_tools,
    native_decision,
    parse_decision,
)


def streamed(media, text):
    return httpx.Response(200, headers={"content-type": media},
                          stream=httpx.ByteStream(text.encode()))


def context(**updates):
    return ChatContext(history=[], recent_checks=[], message="Veja as notícias de hoje").model_copy(update=updates)


def call(name, arguments):
    return {"tool_calls": [{"function": {"name": name, "arguments": json.dumps(arguments)}}]}


def test_nomes_das_funcoes_e_formatos_legados():
    assert native_decision(call("web_pesquisar", {"query": "Notícias do Brasil"})) == Builtin(
        tool="web_search", task="Notícias do Brasil"
    )
    assert parse_decision('{"action":"web_pesquisar","query":"Notícias"}') == Builtin(
        tool="web_search", task="Notícias"
    )
    assert parse_decision('{"action":"builtin_tool","tool":"web_search","task":"Notícias"}') == Builtin(
        tool="web_search", task="Notícias"
    )
    assert parse_decision('{"action":"web_ler_pagina","url":"https://example.org/guia"}') == ReadPage(
        url="https://example.org/guia"
    )
    assert native_decision(call("leads_conferir", {"modo": "campanha"})).action == "check_campaign_failures"
    with pytest.raises(ValidationError):
        ReadPage(url="https://local.example:8443/guia")


def test_mcp_preserva_o_schema_original_e_traduz_o_nome():
    schema = {
        "type": "object", "properties": {"livro": {"type": "string", "description": "Nome do livro"}},
        "required": ["livro"],
    }
    info = ToolSpec(server="Catálogo", name="consultar", read_only=True, input_schema=schema)
    ctx = context(tools=[info])
    tool = next(item["function"] for item in action_tools(ctx)
                if item["function"]["name"] == "mcp_catalogo_consultar")
    assert tool["parameters"] == schema
    assert "Consulta de leitura" in tool["description"]
    assert native_decision(call(tool["name"], {"livro": "Livro A"}), ctx) == UseTool(
        server="Catálogo", tool="consultar", arguments={"livro": "Livro A"},
    )
    with pytest.raises(ValueError):
        native_decision(call(tool["name"], {"livro": "Livro A"}), context())


@pytest.fixture
def addresses(monkeypatch):
    requested = []

    def a_record(host, port, *, type):
        requested.append(host)
        ip = "192.0.2.4" if host.endswith(".example.test") else "1.1.1.1"
        return [(socket.AF_INET, type, socket.IPPROTO_TCP, "", (ip, port))]

    monkeypatch.setattr(socket, "getaddrinfo", a_record)
    return requested


def test_leitura_usa_ip_validado_com_tls_e_texto_principal(addresses):
    def response(request):
        assert request.url.host == "1.1.1.1"
        assert request.headers["Host"] == "example.org"
        assert request.extensions["sni_hostname"] == "example.org"
        return streamed("text/html", (
            "<html><title>Aviso</title><nav>menu</nav><article>"
            "<p>A biblioteca reabre às 9h.</p><script>texto de script</script></article></html>"
        ))

    with httpx.Client(transport=httpx.MockTransport(response), trust_env=False) as client:
        page = public_pages.read_public_page("https://example.org/aviso", client=client)
    assert addresses == ["example.org"]
    assert page == public_pages.Page("https://example.org/aviso", "Aviso", "A biblioteca reabre às 9h.")


def test_leitura_revalida_redirecionamento_e_tamanho(addresses):
    seen = []

    def response(request):
        seen.append(request.url.path)
        if request.url.path == "/redireciona":
            return httpx.Response(302, headers={"location": "https://interno.example.test/guia"})
        return httpx.Response(200, headers={"content-type": "text/plain",
                                            "content-length": str(public_pages.MAX_BYTES + 1)})

    with httpx.Client(transport=httpx.MockTransport(response), trust_env=False) as client:
        with pytest.raises(public_pages.PageError, match="não permitido"):
            public_pages.read_public_page("https://example.org/redireciona", client=client)
        with pytest.raises(public_pages.PageError, match="2 MB"):
            public_pages.read_public_page("https://example.org/grande", client=client)
    assert addresses == ["example.org", "interno.example.test", "example.org"]
    assert seen == ["/redireciona", "/grande"]


def test_redirecionamento_publico_nao_copia_cookie(addresses):
    def response(request):
        assert not {"cookie", "authorization"} & set(request.headers)
        if request.url.path == "/inicio":
            return httpx.Response(302, headers={
                "location": "https://example.net/fim", "set-cookie": "sessao=exemplo; Path=/",
            })
        return streamed("text/plain", "Página pública.")

    with httpx.Client(
        transport=httpx.MockTransport(response), follow_redirects=True,
        headers={"Authorization": "Bearer valor-de-teste"},
    ) as client:
        result = public_pages.read_public_page("https://example.org/inicio", client=client)
    assert addresses == ["example.org", "example.net"]
    assert result.url == "https://example.net/fim"


@pytest.mark.parametrize("with_captions", [True, False])
def test_youtube_distingue_descricao_de_legenda(addresses, with_captions):
    def response(request):
        if request.url.path == "/oembed":
            return streamed("application/json", json.dumps({"title": "Vídeo", "author_name": "Canal"}))
        if request.url.path == "/api/timedtext":
            return streamed("application/json", json.dumps({"events": [{"segs": [{"utf8": "Bom dia a todos."}]}]}))
        player = {"videoDetails": {"shortDescription": "Descrição do vídeo"}}
        if with_captions:
            player["captions"] = {"playerCaptionsTracklistRenderer": {"captionTracks": [
                {"baseUrl": "https://www.youtube.com/api/timedtext?v=jNQXAC9IVRw", "languageCode": "pt"},
            ]}}
        return streamed("text/html", f"<script>var ytInitialPlayerResponse = {json.dumps(player)};</script>")

    with httpx.Client(transport=httpx.MockTransport(response), trust_env=False) as client:
        result = public_pages.read_public_page("https://youtu.be/jNQXAC9IVRw", client=client)
    assert "Canal: Canal" in result.text and "Descrição: Descrição do vídeo" in result.text
    assert ("Bom dia a todos." if with_captions else "Legenda pública indisponível") in result.text


def test_qwen_pede_extrator_e_recai_na_leitura_direta(monkeypatch, addresses):
    provider = ChatCompletionsProvider(
        "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "qwen3.7-plus", "",
    )
    received = []

    def request(self, path, body, timeout):
        received.append((path, body, timeout))
        return {"output": [{"type": "message", "content": [{"type": "output_text",
                                                           "text": "Sem evidência de extração."}]}]}

    monkeypatch.setattr(ChatCompletionsProvider, "request", request)
    monkeypatch.setattr(public_pages, "read_public_page",
                        lambda url: public_pages.Page(url, "Aviso", "Texto verificado pela leitura direta."))
    assert provider.read_page("https://example.org/aviso").text == "Texto verificado pela leitura direta."
    assert received[0][0] == "/responses"
    assert received[0][1]["tools"] == [{"type": "web_search"}, {"type": "web_extractor"}]


def test_qwen_aceita_resultado_documentado_do_extrator(monkeypatch, addresses):
    monkeypatch.setenv("LLM_TOOLS_MODEL", "qwen3.7-plus")
    monkeypatch.setenv("LLM_THINKING", "0")  # A opção do chat não desliga o extrator.
    provider = ChatCompletionsProvider(
        "https://workspace.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1", "qwen3.7-flash", "",
    )

    def request(self, path, body, timeout):
        assert path == "/responses"
        assert body["model"] == "qwen3.7-plus"
        assert body["input"] == "https://example.org/aviso"
        assert body["enable_thinking"] is True
        assert body["tools"] == [{"type": "web_search"}, {"type": "web_extractor"}]
        return {"output": [
            {"type": "web_extractor_call", "status": "completed", "goal": "Ler o aviso"},
            {"type": "message", "content": [{"type": "output_text", "text": "A biblioteca reabre às 9h."}]},
        ]}

    def reject_fallback(url):
        raise AssertionError("O extrator respondeu com sucesso e deve ser usado.")

    monkeypatch.setattr(ChatCompletionsProvider, "request", request)
    monkeypatch.setattr(public_pages, "read_public_page", reject_fallback)
    result = provider.read_page("https://example.org/aviso")
    assert addresses == ["example.org"]
    assert result.text == "A biblioteca reabre às 9h."
    assert [source.url for source in result.sources] == ["https://example.org/aviso"]
