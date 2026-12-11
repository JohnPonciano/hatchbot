"""Busca web e leitura de páginas: parsing e proteção contra rede interna."""

import pytest

from app.web_tools import WebToolError, _SearchParser, _TextParser, public_url


def test_search_parser_extracts_results_and_unwraps_redirect():
    html = (
        '<li class="b_algo"><h2><a href="https://example.com/noticia">Título</a></h2>'
        '<div class="b_caption"><p>Resumo da notícia</p></div></li>'
        '<li class="b_algo"><h2><a href="https://www.bing.com/ck/a?u=a1aHR0cHM6Ly9vdXRyby5jb20v">Outro</a></h2>'
        "<p>Outro resumo</p></li>"
    )
    parser = _SearchParser()
    parser.feed(html)
    assert parser.results == [
        {"title": "Título", "url": "https://example.com/noticia", "snippet": "Resumo da notícia"},
        {"title": "Outro", "url": "https://outro.com/", "snippet": "Outro resumo"},
    ]


def test_text_parser_skips_script_and_keeps_blocks():
    parser = _TextParser()
    parser.feed("<title>Título</title><script>var x=1;</script><p>Olá</p><p>Mundo</p>")
    assert parser.title == "Título"
    assert parser.text() == "Olá\nMundo"


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8077/api",
        "http://127.0.0.1/",
        "http://192.168.0.1/",
        "http://10.0.0.5/",
        "http://api/",
        "http://db.internal/",
        "ftp://example.com/",
        "não é url",
    ],
)
def test_public_url_blocks_internal_and_invalid(url):
    with pytest.raises(WebToolError):
        public_url(url)


def test_public_url_allows_public_destination(monkeypatch):
    monkeypatch.setattr(
        "app.web_tools.socket.getaddrinfo",
        lambda host, port: [(2, 1, 6, "", ("93.184.216.34", 0))],
    )
    assert public_url("https://example.com/noticia") == "https://example.com/noticia"


def test_public_url_blocks_dns_pointing_inside(monkeypatch):
    monkeypatch.setattr(
        "app.web_tools.socket.getaddrinfo",
        lambda host, port: [(2, 1, 6, "", ("127.0.0.1", 0))],
    )
    with pytest.raises(WebToolError):
        public_url("https://evil.example.com/")
