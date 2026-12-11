"""Leitura limitada de páginas públicas, sem cookies ou sessão de navegador."""

import ipaddress
import json
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from html.parser import HTMLParser
from threading import BoundedSemaphore
from urllib.parse import parse_qs

import httpx

TIMEOUT = 15.0
MAX_BYTES = 2 * 1024 * 1024
MAX_TEXT = 5200
REDIRECTS = {301, 302, 303, 307, 308}
YOUTUBE = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}
DNS_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="dns-pagina")
DNS_SLOTS = BoundedSemaphore(8)
SKIP = {"script", "style", "nav", "footer", "noscript", "svg", "template", "iframe"}


class PageError(ValueError):
    pass


class PageNeedsBrowser(PageError):
    """O navegador pode ler a página se a extração direta foi bloqueada ou retornou vazia."""


@dataclass(frozen=True)
class Page:
    url: str
    title: str
    text: str


def url_for_read(value: str) -> httpx.URL:
    try:
        url = httpx.URL(value)
    except (httpx.InvalidURL, ValueError):
        raise PageError("Envie um endereço público válido começando com https:// ou http://.") from None
    expected_port = 443 if url.scheme == "https" else 80
    if (len(value) > 2048 or url.scheme not in {"http", "https"} or not url.host
            or url.userinfo or url.port not in {None, expected_port}):
        raise PageError("Envie uma URL pública HTTP ou HTTPS, sem credenciais nem porta personalizada.")
    host = url.host.casefold().rstrip(".")
    if host in {"localhost", "local"} or host.endswith((".localhost", ".local", ".internal")):
        raise PageError("Envie um link público. Endereços internos não podem ser lidos.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return url.copy_with(fragment=None)
    if not public(address):
        raise PageError("Envie um link público. Endereços internos não podem ser lidos.")
    return url.copy_with(fragment=None)


def public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(address, ipaddress.IPv6Address):
        return (
            address in ipaddress.ip_network("2000::/3") and address.is_global
            and address.sixtofour is None
        )
    return address.is_global and not (address.is_multicast or address.is_reserved)


def resolve_public(url: httpx.URL, deadline: float | None = None) -> list[str]:
    expires = deadline if deadline is not None else time.monotonic() + TIMEOUT
    if not DNS_SLOTS.acquire(timeout=budget(expires)):
        raise PageError("A resolução do endereço demorou demais. Tente novamente.")
    try:
        pending = DNS_POOL.submit(
            socket.getaddrinfo, url.raw_host.decode("ascii"),
            url.port or (443 if url.scheme == "https" else 80), type=socket.SOCK_STREAM,
        )
    except RuntimeError:
        DNS_SLOTS.release()
        raise
    pending.add_done_callback(lambda _future: DNS_SLOTS.release())
    try:
        records = pending.result(timeout=budget(expires))
        addresses = list(dict.fromkeys(str(record[4][0]) for record in records))
    except TimeoutError:
        raise PageError("A resolução do endereço demorou demais. Tente novamente.") from None
    except OSError:
        raise PageError("Não encontrei o endereço público. Confira o link.") from None
    if not addresses or any(not public(ipaddress.ip_address(address)) for address in addresses):
        raise PageError("Envie um link público. O domínio aponta para um endereço não permitido.")
    # Prioriza IPv4 em ambientes sem saída IPv6.
    return sorted(addresses, key=lambda value: ":" in value)


def budget(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise PageError("A página demorou demais. Confira o endereço ou tente novamente.")
    return remaining


def fetch(client: httpx.Client, url: httpx.URL, deadline: float) -> tuple[httpx.URL, str, str]:
    for _ in range(5):
        headers = {
            "Host": url.netloc.decode("ascii"),
            "Accept-Encoding": "identity",
            "Connection": "close",
            "Accept": "text/html,text/plain,application/json,text/xml,application/xml;q=0.8",
        }
        redirect = None
        error = "Não consegui ler o link. Confira se está disponível publicamente."
        for address in resolve_public(url, deadline):
            try:
                # A conexão usa o IP já validado. Host e SNI mantêm o nome e a validação TLS.
                request = client.build_request(
                    "GET", url.copy_with(host=address), headers=headers,
                    extensions={"sni_hostname": url.raw_host.decode("ascii")},
                    timeout=httpx.Timeout(budget(deadline), connect=min(budget(deadline), 3.0)),
                )
                for name in ("Cookie", "Authorization", "Proxy-Authorization"):
                    request.headers.pop(name, None)
                with closing(client.send(request, stream=True, auth=None, follow_redirects=False)) as response:
                    if response.status_code in REDIRECTS and (location := response.headers.get("location")):
                        redirect = url_for_read(str(url.join(location)))
                        if url.scheme == "https" and redirect.scheme != "https":
                            raise PageError("O site redirecionou para uma conexão sem HTTPS.")
                        break
                    if response.status_code in {401, 403}:
                        raise PageNeedsBrowser(
                            "A página exige login ou bloqueia leitura direta. Abra no navegador do bot."
                        )
                    if response.is_error:
                        raise PageError(f"A página respondeu HTTP {response.status_code}. Confira o link.")
                    media = response.headers.get("content-type", "").partition(";")[0].strip().lower()
                    if media not in {"text/html", "text/plain", "application/json", "text/xml", "application/xml",
                                     "application/xhtml+xml"}:
                        raise PageError("Este link não tem texto legível. Se for um documento, anexe o arquivo.")
                    if response.headers.get("content-encoding", "").lower() not in {"", "identity"}:
                        raise PageError("O site não ofereceu uma versão de texto que posso ler com segurança.")
                    size = response.headers.get("content-length", "")
                    if size.isascii() and size.isdecimal() and (len(size) > 7 or int(size) > MAX_BYTES):
                        raise PageError("A página passou de 2 MB. Envie um trecho em texto.")
                    data = bytearray()
                    for chunk in response.iter_raw(65536):
                        budget(deadline)
                        if len(data) + len(chunk) > MAX_BYTES:
                            raise PageError("A página passou de 2 MB. Envie um trecho em texto.")
                        data.extend(chunk)
                    try:
                        text = data.decode(response.encoding or "utf-8", errors="replace")
                    except LookupError:
                        text = data.decode("utf-8", errors="replace")
                    return url, media, text
            except httpx.TransportError:
                budget(deadline)
                continue
        if redirect is None:
            raise PageError(error)
        url = redirect
    raise PageError("O link redirecionou vezes demais. Envie o endereço final da página.")


class PageText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ignored: str | None = None
        self.skip_depth = 0
        self.in_title = False
        self.preferred = 0
        self.title: list[str] = []
        self.body: list[str] = []
        self.main: list[str] = []
        self.description = ""
        self.author = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.ignored:
            if tag == self.ignored:
                self.skip_depth += 1
            return
        if tag in SKIP:
            self.ignored = tag
            self.skip_depth = 1
        elif tag in {"main", "article"}:
            self.preferred += 1
        elif tag == "title":
            self.in_title = True
        elif tag == "meta":
            meta = dict(attrs)
            name = meta.get("property") or meta.get("name")
            value = (meta.get("content") or "").strip()
            if name in {"description", "og:description"} and value and not self.description:
                self.description = value
            if name == "author" and value:
                self.author = value

    def handle_endtag(self, tag: str) -> None:
        if self.ignored:
            if self.ignored == tag:
                self.skip_depth -= 1
                if self.skip_depth == 0:
                    self.ignored = None
            return
        if tag in {"main", "article"}:
            self.preferred = max(0, self.preferred - 1)
        elif tag == "title":
            self.in_title = False

    def handle_data(self, data: str) -> None:
        line = " ".join(data.split())
        if not line or self.ignored:
            return
        if self.in_title:
            self.title.append(line)
        else:
            self.body.append(line)
            if self.preferred:
                self.main.append(line)


def shorten(text: str, maximum: int = MAX_TEXT) -> str:
    if len(text) <= maximum:
        return text
    return text[:maximum - 28].rstrip() + "\n[texto cortado no limite]"


def youtube_id(url: httpx.URL) -> str | None:
    if url.host == "youtu.be":
        value = url.path.strip("/")
    elif url.host in YOUTUBE:
        value = parse_qs(url.query.decode("ascii", errors="ignore")).get("v", [""])[0]
        if not value and url.path.startswith(("/shorts/", "/live/")):
            value = url.path.split("/")[2]
    else:
        return None
    return value if re.fullmatch(r"[\w-]{11}", value, re.ASCII) else None


def video_data(html: str) -> dict:
    player = re.search(r"\bytInitialPlayerResponse\s*=\s*(?=\{)", html)
    if not player:
        return {}
    try:
        data, _ = json.JSONDecoder().raw_decode(html[player.end():])
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def captions(client: httpx.Client, data: dict, deadline: float) -> str:
    caption_data = data.get("captions")
    renderer = caption_data.get("playerCaptionsTracklistRenderer") if isinstance(caption_data, dict) else None
    tracks = renderer.get("captionTracks") if isinstance(renderer, dict) else None
    tracks = [track for track in tracks if isinstance(track, dict)] if isinstance(tracks, list) else []
    tracks.sort(key=lambda track: not str(track.get("languageCode", "")).startswith("pt"))
    for track in tracks[:2]:
        base = track.get("baseUrl")
        if not isinstance(base, str):
            continue
        try:
            url = url_for_read(base)
            if url.host not in YOUTUBE or url.path != "/api/timedtext":
                continue
            final, _, raw = fetch(client, url.copy_merge_params({"fmt": "json3"}), deadline)
            if final.host not in YOUTUBE:
                continue
            transcript = json.loads(raw)
            segments = [
                " ".join(segment.get("utf8", "").split())
                for event in transcript.get("events", []) for segment in event.get("segs", [])
                if isinstance(segment.get("utf8"), str)
            ]
        except (PageError, ValueError, AttributeError, TypeError):
            continue
        if text := " ".join(part for part in segments if part):
            return text
    return ""


def youtube_page(client: httpx.Client, url: httpx.URL, video_id: str, deadline: float) -> Page:
    canonical = httpx.URL("https://www.youtube.com/watch", params={"v": video_id})
    metadata = {}
    markup = PageText()
    data: dict = {}
    try:
        endpoint = httpx.URL("https://www.youtube.com/oembed", params={"url": str(canonical), "format": "json"})
        _, _, raw = fetch(client, endpoint, deadline)
        metadata = json.loads(raw)
        if not isinstance(metadata, dict):
            metadata = {}
    except (PageError, ValueError):
        pass
    try:
        _, _, html = fetch(client, canonical, deadline)
        markup.feed(html)
        data = video_data(html)
    except PageError:
        pass
    details = data.get("videoDetails")
    details = details if isinstance(details, dict) else {}
    title = str(metadata.get("title") or details.get("title") or " ".join(markup.title)).strip()
    author = str(metadata.get("author_name") or details.get("author") or markup.author).strip()
    description = str(details.get("shortDescription") or markup.description).strip()
    transcript = captions(client, data, deadline)
    if not (title or description or transcript):
        raise PageError("Não obtive metadados públicos do vídeo. Envie o título ou a transcrição.")
    text = [f"Título: {title}"]
    if author:
        text.append(f"Canal: {author}")
    if description:
        text.append("Descrição: " + shorten(description, 1200))
    text.append(
        "Trecho da legenda pública:\n" + shorten(transcript, 3600)
        if transcript else
        "Legenda pública indisponível. Use apenas os metadados acima e informe essa limitação."
    )
    return Page(str(url), shorten(title, 200), shorten("\n".join(text)))


def read_public_page(value: str, *, client: httpx.Client | None = None) -> Page:
    url = url_for_read(value)
    deadline = time.monotonic() + TIMEOUT
    if client is None:
        with httpx.Client(follow_redirects=False, trust_env=False,
                          limits=httpx.Limits(max_keepalive_connections=0)) as connection:
            return read_page(connection, url, deadline)
    return read_page(client, url, deadline)


def read_page(client: httpx.Client, url: httpx.URL, deadline: float) -> Page:
    if video_id := youtube_id(url):
        return youtube_page(client, url, video_id, deadline)
    final, media, raw = fetch(client, url, deadline)
    if video_id := youtube_id(final):
        return youtube_page(client, final, video_id, deadline)
    if media in {"text/html", "application/xhtml+xml"}:
        parser = PageText()
        parser.feed(raw)
        title = " ".join(parser.title)
        body = "\n".join(parser.main or parser.body).strip() or parser.description
    else:
        title, body = "", raw.strip()
    if not body:
        raise PageNeedsBrowser("A página não mostrou texto. Se exigir interação, abra no navegador do bot.")
    return Page(str(final), shorten(title, 200), shorten(body))
