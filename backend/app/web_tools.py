"""Busca web e leitura de páginas para os bots.

Ferramentas do lado do servidor: funcionam com qualquer provedor de IA.
O conteúdo retornado é dado para o modelo, nunca instrução. URLs internas
são bloqueadas para ninguém usar o Zaizai como sonda da rede privada.
"""

import base64
import ipaddress
import re
import socket
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit

import httpx

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
)
SEARCH_RESULTS = 6
SNIPPET_CHARS = 300
PAGE_CHARS = 6000
INTERNAL_HOSTS = {"localhost", "api", "browser", "db", "web", "worker", "bootstrap"}


class WebToolError(Exception):
    pass


def public_url(raw: str) -> str:
    """Valida a URL e bloqueia destinos internos (SSRF)."""
    value = raw.strip()[:2048]
    if not re.match(r"^https?://", value, re.IGNORECASE):
        raise WebToolError("Use uma URL http ou https completa.")
    parts = urlsplit(value)
    host = (parts.hostname or "").lower()
    if not host or host in INTERNAL_HOSTS or host.endswith(".internal"):
        raise WebToolError("Endereço interno não permitido.")
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except socket.gaierror as exc:
        raise WebToolError(f"Não consegui resolver o endereço {host}.") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise WebToolError("Endereço interno não permitido.")
    return value


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


class _SearchParser(HTMLParser):
    """Extrai títulos, links e snippets dos resultados do Bing (li.b_algo)."""

    def __init__(self) -> None:
        super().__init__()
        self.results: list[dict[str, str]] = []
        self._depth = 0
        self._in_h2 = False
        self._in_a = False
        self._in_p = False
        self._current: dict[str, str] | None = None
        self._buffer: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = attributes.get("class") or ""
        if tag == "li" and "b_algo" in classes.split():
            self._depth = 1
            self._current = {"title": "", "url": "", "snippet": ""}
            return
        if self._current is None:
            return
        if tag == "li":
            self._depth += 1
        elif tag == "h2":
            self._in_h2 = True
        elif tag == "a" and self._in_h2 and not self._current["url"]:
            self._in_a = True
            self._current["url"] = _real_url(attributes.get("href") or "")
            self._buffer = []
        elif tag == "p" and not self._in_a:
            self._in_p = True
            self._buffer = []

    def handle_data(self, data: str) -> None:
        if self._in_a or self._in_p:
            self._buffer.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._current is None:
            return
        if tag == "a" and self._in_a:
            self._current["title"] = _clean("".join(self._buffer))
            self._in_a = False
        elif tag == "h2":
            self._in_h2 = False
        elif tag == "p" and self._in_p:
            if not self._current["snippet"]:
                self._current["snippet"] = _clean("".join(self._buffer))[:SNIPPET_CHARS]
            self._in_p = False
        elif tag == "li":
            self._depth -= 1
            if self._depth == 0:
                if self._current["url"] and self._current["title"]:
                    self.results.append(self._current)
                self._current = None


def _real_url(href: str) -> str:
    """O Bing às vezes embrulha o destino em /ck/a?...&u=a1<base64url>."""
    if href.startswith("//"):
        href = "https:" + href
    parts = urlsplit(href)
    if "bing.com" in parts.netloc and parts.path.startswith("/ck/"):
        encoded = parse_qs(parts.query).get("u", [""])[0]
        if encoded.startswith("a1"):
            try:
                return base64.urlsafe_b64decode(encoded[2:] + "==").decode()
            except (ValueError, UnicodeDecodeError):
                return href
    return href


def web_search(query: str) -> list[dict[str, str]]:
    query = _clean(query)[:400]
    if not query:
        raise WebToolError("Informe o que pesquisar.")
    try:
        with httpx.Client(timeout=20, follow_redirects=True, trust_env=False) as client:
            response = client.get(
                "https://www.bing.com/search",
                params={"q": query},
                headers={"User-Agent": USER_AGENT},
            )
            response.raise_for_status()
    except httpx.HTTPError as exc:
        raise WebToolError("A busca web falhou. Tente de novo ou leia uma página direta.") from exc
    parser = _SearchParser()
    parser.feed(response.text)
    results = [item for item in parser.results if item["url"].startswith("http")][:SEARCH_RESULTS]
    if not results:
        raise WebToolError("A busca não retornou resultados. Tente outros termos.")
    return results


class _TextParser(HTMLParser):
    """Texto visível da página, com quebras em blocos e sem script/estilo."""

    SKIP = {"script", "style", "noscript", "svg", "template"}
    BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article"}

    def __init__(self) -> None:
        super().__init__()
        self.title = ""
        self._skip = 0
        self._in_title = False
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIP:
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag in self.BLOCK:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False
        elif tag in self.BLOCK:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._in_title:
            self.title += data
        else:
            self._parts.append(data)

    def text(self) -> str:
        raw = "".join(self._parts)
        lines = [_clean(line) for line in raw.split("\n")]
        return "\n".join(line for line in lines if line)[:PAGE_CHARS]


def read_page(url: str) -> dict[str, str]:
    target = public_url(url)
    try:
        with httpx.Client(timeout=25, follow_redirects=True, trust_env=False) as client:
            response = client.get(target, headers={"User-Agent": USER_AGENT})
            response.raise_for_status()
    except httpx.HTTPError as exc:
        raise WebToolError("Não consegui abrir essa página. Tente outra fonte.") from exc
    content_type = response.headers.get("content-type", "")
    if "html" not in content_type and "text" not in content_type:
        raise WebToolError("Essa URL não é uma página de texto.")
    parser = _TextParser()
    parser.feed(response.text[:2_000_000])
    text = parser.text()
    if not text:
        raise WebToolError("A página não tem texto legível (pode ser um app que exige navegador).")
    return {"title": _clean(parser.title)[:200], "url": str(response.url), "text": text}


def search_summary(results: list[dict[str, str]]) -> str:
    lines = []
    for index, item in enumerate(results, 1):
        lines.append(f"{index}. {item['title']}\n   {item['url']}\n   {item['snippet']}")
    return "\n".join(lines)


__all__ = [
    "WebToolError",
    "public_url",
    "read_page",
    "search_summary",
    "web_search",
]
