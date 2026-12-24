"""Navegador isolado dos bots.

Cada bot tem um perfil Chromium persistente (cookies e logins próprios). A tela é transmitida
por CDP screencast e os eventos de mouse e teclado chegam pelo mesmo WebSocket. O serviço só
aceita chamadas da API, autenticadas por BROWSER_TOKEN; a API confere o dono do bot.
"""

import asyncio
import base64
import contextlib
import ipaddress
import json
import logging
import math
import os
import random
import re
import secrets
import shutil
import sqlite3
import tempfile
import time
import zlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import FastAPI, Header, HTTPException, Response, WebSocket, WebSocketDisconnect
from playwright.async_api import (
    BrowserContext,
    CDPSession,
    Page,
    Playwright,
    Route,
    async_playwright,
)
from playwright.async_api import Error as PlaywrightError

import site_login
from egress import public_ip, start as start_egress

logger = logging.getLogger("browser")
PROFILE_DIR = Path(os.getenv("PROFILE_DIR", "/profiles"))
MAX_SESSIONS = int(os.getenv("BROWSER_MAX_SESSIONS", "3"))
MAX_TABS = int(os.getenv("BROWSER_MAX_TABS", "6"))
IDLE_SECONDS = int(os.getenv("BROWSER_IDLE_SECONDS", "120"))
# Agente sem nenhum contato (nem do worker, nem de quem assiste) por este tempo é
# considerado abandonado: o worker morreu no meio e o bot ficava travado para sempre.
AGENT_STALE_SECONDS = int(os.getenv("BROWSER_AGENT_STALE_SECONDS", "600"))
CHECK_TIMEOUT = float(os.getenv("BROWSER_CHECK_TIMEOUT", "45"))
VIEWPORT = {"width": 1280, "height": 800}
CAPTURE_MAX_BYTES = 10 * 1024 * 1024
CAPTURE_MAX_PIXELS = 20_000_000
# Chromium enxuto: sem GPU, extensões, sincronização, tradução e serviços em segundo plano,
# e com menos processos de renderização. Corta memória e CPU sem mudar o que a página mostra.
LIGHT_ARGS = (
    "--disable-blink-features=AutomationControlled",
    "--disable-gpu", "--disable-extensions", "--disable-component-extensions-with-background-pages",
    "--disable-background-networking", "--disable-component-update", "--disable-default-apps",
    "--disable-sync", "--disable-domain-reliability", "--disable-breakpad", "--metrics-recording-only",
    "--no-first-run", "--no-default-browser-check", "--mute-audio", "--disable-client-side-phishing-detection",
    "--disable-features=Translate,MediaRouter,OptimizationHints,AcceptCHFrame,InterestFeedContentSuggestions,"
    "CalculateNativeWinOcclusion,AutofillServerCommunication,BackForwardCache",
    f"--renderer-process-limit={int(os.getenv('BROWSER_RENDERERS', '2'))}",
    f"--js-flags=--max-old-space-size={int(os.getenv('BROWSER_JS_HEAP_MB', '512'))}",
)
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
)
INTERNAL_HOSTS = {"localhost", "api", "browser", "db", "web", "worker", "bootstrap"}
KEY_PATTERN = re.compile(r"^[A-Za-z0-9+]{1,40}$")
BUTTONS = {"left", "right", "middle"}
CHROME_EPOCH_OFFSET = 11_644_473_600
# Travas que o Chromium deixa no perfil. Se o contêiner cair sem fechar o navegador, elas
# apontam para um processo que não existe mais e o perfil não abre: parece que o login sumiu.
STALE_LOCKS = ("SingletonLock", "SingletonSocket", "SingletonCookie")
# Pastas internas do volume; nunca são perfis de bot.
RESERVED = {".retired", ".trash"}


class Busy(Exception):
    pass


class Retired(Exception):
    pass


def token_ok(value: str | None) -> bool:
    expected = os.getenv("BROWSER_TOKEN", "")
    return bool(expected) and secrets.compare_digest(value or "", expected)


def is_internal(url: str) -> bool:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return True
    if not host or host in INTERNAL_HOSTS or host.endswith(".internal"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return not public_ip(str(address))


SCHEME = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.-]*):(.*)$", re.S)


def normalize_url(raw: str) -> str | None:
    value = raw.strip()[:2048]
    if not value:
        return None
    # Esquema sem "//" (data:, about:, javascript:, file:) nunca vira busca:
    # mandaria o conteúdo local para um buscador externo sem intenção explícita.
    # "host:porta" (resto só de dígitos) não é esquema e segue o caminho normal.
    matched = SCHEME.match(value)
    if matched and not value.lower().startswith(("http://", "https://")) \
            and not re.fullmatch(r"\d+([/?#].*)?", matched.group(2), re.S):
        return None
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", value):
        value = ("https://" + value) if "." in value and " " not in value \
            else "https://www.google.com/search?q=" + value.replace(" ", "+")
    try:
        parts = urlsplit(value)
        if (parts.scheme not in {"http", "https"} or is_internal(value)
                or parts.username is not None or parts.port not in {None, 80, 443}):
            return None
    except ValueError:
        return None
    if parts.scheme == "http":
        return parts._replace(scheme="https", netloc=parts.netloc.removesuffix(":80")).geturl()
    return value


def number(value: Any, low: float, high: float) -> float:
    try:
        return min(max(float(value), low), high)
    except (TypeError, ValueError):
        return low


class Session:
    def __init__(self, key: str, context: BrowserContext) -> None:
        self.key = key
        self.context = context
        self.page: Page | None = None
        self.cdp: CDPSession | None = None
        self.casting = False
        self.viewers: set[asyncio.Queue[str]] = set()
        self.last_used = time.monotonic()
        self.last_frame: str | None = None
        self.switching = asyncio.Lock()
        self.tab_ids: dict[Page, int] = {}
        self.next_tab = 1
        # Modo agente: o bot está usando o navegador sozinho. paused = a pessoa assumiu.
        self.agent: dict[str, Any] | None = None
        # Último snapshot entregue ao agente: base para autocurar o locator na hora do clique.
        self.last_elements: list[dict[str, Any]] = []
        # O próximo snapshot anexa uma captura (passo "look" do agente).
        self.want_look = False
        # Verificação periódica em andamento: o reaper e o limite de sessões não fecham.
        self.checking = False

    def in_use(self) -> bool:
        return bool(self.viewers) or self.agent is not None or self.checking

    def broadcast(self, message: str) -> None:
        for queue in list(self.viewers):
            if queue.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            queue.put_nowait(message)

    def pages(self) -> list[Page]:
        return [page for page in self.context.pages if not page.is_closed()]

    def find(self, tab_id: Any) -> Page | None:
        for page, value in self.tab_ids.items():
            if value == tab_id and not page.is_closed():
                return page
        return None

    async def state(self) -> str:
        tabs = []
        for page in self.pages():
            title = ""
            with contextlib.suppress(PlaywrightError, TimeoutError):
                title = await asyncio.wait_for(page.title(), 1.5)
            tabs.append({
                "id": self.tab_ids.get(page, 0),
                "title": title[:120],
                "url": page.url,
                "active": page is self.page,
            })
        return json.dumps({
            "type": "state",
            "url": self.page.url if self.page and not self.page.is_closed() else "",
            "tabs": tabs,
            "agent": self.agent,
        })

    async def publish(self) -> None:
        self.broadcast(await self.state())

    def track(self, page: Page) -> None:
        """Registra a aba uma única vez e avisa os espectadores quando ela muda."""
        if page in self.tab_ids:
            return
        self.tab_ids[page] = self.next_tab
        self.next_tab += 1
        page.on("close", lambda _: asyncio.create_task(self._closed(page)))
        page.on("framenavigated", lambda frame: frame == page.main_frame and asyncio.create_task(self.publish()))
        page.on("framenavigated", lambda frame: frame == page.main_frame and asyncio.create_task(ensure_cursor(page)))
        page.on("load", lambda _: asyncio.create_task(self.publish()))

    async def opened(self, page: Page) -> None:
        """Aba aberta pelo próprio site (popup, target=_blank)."""
        self.track(page)
        if len(self.pages()) > MAX_TABS:
            with contextlib.suppress(PlaywrightError):
                await page.close()
            self.broadcast(json.dumps({"type": "error", "message": f"Limite de {MAX_TABS} abas abertas."}))
            return
        await self.attach(page)

    async def attach(self, page: Page) -> None:
        self.track(page)
        async with self.switching:
            if self.cdp is not None:
                with contextlib.suppress(PlaywrightError):
                    await self.cdp.detach()
                self.cdp = None
            self.page = page
            with contextlib.suppress(PlaywrightError):
                await page.bring_to_front()
            cdp = await self.context.new_cdp_session(page)
            self.cdp = cdp
            cdp.on("Page.screencastFrame", lambda params: asyncio.create_task(self._frame(cdp, params)))
            self.casting = False
            if self.viewers:
                await self._cast(True)
        await self.publish()

    async def _cast(self, on: bool) -> None:
        """Transmite a tela só enquanto alguém assiste: sem espectador, nada de codificar JPEG."""
        if self.cdp is None or self.casting == on:
            return
        with contextlib.suppress(PlaywrightError):
            if on:
                await self.cdp.send("Page.startScreencast", {
                    "format": "jpeg", "quality": 62,
                    "maxWidth": VIEWPORT["width"], "maxHeight": VIEWPORT["height"],
                })
            else:
                await self.cdp.send("Page.stopScreencast")
            self.casting = on

    async def watch(self, queue: asyncio.Queue[str]) -> None:
        self.viewers.add(queue)
        async with self.switching:
            await self._cast(True)

    async def unwatch(self, queue: asyncio.Queue[str]) -> None:
        self.viewers.discard(queue)
        if not self.viewers:
            self.last_frame = None
            async with self.switching:
                await self._cast(False)

    async def _frame(self, cdp: CDPSession, params: dict[str, Any]) -> None:
        with contextlib.suppress(PlaywrightError):
            await cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})
        if cdp is not self.cdp:
            return
        self.last_frame = json.dumps({"type": "frame", "data": params["data"]})
        self.broadcast(self.last_frame)

    async def _closed(self, closed: Page) -> None:
        self.tab_ids.pop(closed, None)
        if self.page is not closed:
            await self.publish()
            return
        with contextlib.suppress(PlaywrightError):
            pages = self.pages()
            await self.attach(pages[-1] if pages else await self.context.new_page())

    async def new_tab(self, raw_url: Any) -> None:
        if len(self.pages()) >= MAX_TABS:
            self.broadcast(json.dumps({"type": "error", "message": f"Limite de {MAX_TABS} abas abertas."}))
            return
        url = normalize_url(raw_url) if isinstance(raw_url, str) and raw_url.strip() else None
        if isinstance(raw_url, str) and raw_url.strip() and url is None:
            self.broadcast(json.dumps({"type": "error", "message": "Endereço não permitido."}))
            return
        # O evento "page" do contexto chama opened(), que já torna a nova aba ativa.
        page = await self.context.new_page()
        if url:
            await page.goto(url, wait_until="commit", timeout=25_000)

    def agent_driving(self) -> bool:
        return bool(self.agent and not self.agent["paused"])

    async def control(self, command: Any) -> None:
        """Assumir controle (pause), devolver ao bot (resume) ou parar o agente (stop)."""
        if self.agent is None:
            return
        if command == "pause":
            self.agent.update(paused=True, step="Você está no controle")
        elif command == "resume":
            self.agent.update(paused=False, step="Voltando ao trabalho…")
        elif command == "stop":
            self.agent.update(stopped=True, paused=False, step="Parando…")
        else:
            return
        await self.publish()

    async def handle(self, event: dict[str, Any]) -> None:
        self.last_used = time.monotonic()
        kind = event.get("type")
        if kind in {"agent_pause", "agent_resume", "agent_stop"}:
            await self.control(str(kind).removeprefix("agent_"))
            return
        if self.agent_driving():
            # Enquanto o bot dirige, a tela é só para assistir: o clique é "Assumir controle".
            return
        if kind == "new_tab":
            await self.new_tab(event.get("url"))
            return
        if kind == "switch_tab":
            target = self.find(event.get("id"))
            if target is not None and target is not self.page:
                await self.attach(target)
            return
        if kind == "close_tab":
            target = self.find(event.get("id"))
            if target is not None:
                if len(self.pages()) == 1:
                    await self.context.new_page()
                await target.close()
            return
        page = self.page
        if page is None or page.is_closed():
            return
        if kind in ("mouse", "wheel"):
            await ensure_cursor(page)
        x = number(event.get("x"), 0, VIEWPORT["width"])
        y = number(event.get("y"), 0, VIEWPORT["height"])
        if kind == "mouse":
            button = event.get("button") if event.get("button") in BUTTONS else "left"
            clicks = int(number(event.get("clicks", 1), 1, 3))
            action = event.get("action")
            await page.mouse.move(x, y)
            if action == "down":
                await page.mouse.down(button=button, click_count=clicks)
            elif action == "up":
                await page.mouse.up(button=button, click_count=clicks)
        elif kind == "wheel":
            await page.mouse.move(x, y)
            await page.mouse.wheel(number(event.get("dx"), -3000, 3000), number(event.get("dy"), -3000, 3000))
        elif kind == "text" and isinstance(event.get("text"), str):
            await page.keyboard.insert_text(event["text"][:4000])
        elif kind == "key" and isinstance(event.get("key"), str) and KEY_PATTERN.match(event["key"]):
            await page.keyboard.press(event["key"])
        elif kind == "navigate" and isinstance(event.get("url"), str):
            url = normalize_url(event["url"])
            if url is None:
                self.broadcast(json.dumps({"type": "error", "message": "Endereço não permitido."}))
                return
            await page.goto(url, wait_until="commit", timeout=25_000)
        elif kind == "back":
            await page.go_back(wait_until="commit", timeout=15_000)
        elif kind == "forward":
            await page.go_forward(wait_until="commit", timeout=15_000)
        elif kind == "reload":
            await page.reload(wait_until="commit", timeout=25_000)


SNAPSHOT_JS = """() => {
  const clearZz = (root) => {
    for (const old of root.querySelectorAll('[data-zz]')) old.removeAttribute('data-zz')
    for (const el of root.querySelectorAll('*')) if (el.shadowRoot) clearZz(el.shadowRoot)
  }
  clearZz(document)
  const selector = 'a[href],button,input:not([type=hidden]),textarea,select,summary,' +
    '[role=button],[role=link],[role=textbox],[role=tab],[role=menuitem],[role=option],' +
    '[role=checkbox],[role=combobox],[role=searchbox],[contenteditable=""],[contenteditable=true],' +
    '[role=listitem],[role=row],[role=gridcell],[role=treeitem],[role=article]'
  const elements = []
  let index = 0
  let sawShadow = false
  const shadowText = []
  const nodes = []
  const collect = (root) => {
    for (const el of root.querySelectorAll('*')) {
      if (el.shadowRoot) {
        sawShadow = true
        shadowText.push(el.shadowRoot.textContent || '')
        collect(el.shadowRoot)
      }
      if (el.matches(selector)) nodes.push(el)
    }
  }
  collect(document)
  for (const el of nodes) {
    if (elements.length >= 60) break
    const box = el.getBoundingClientRect()
    if (box.width < 2 || box.height < 2 || box.bottom < 0 || box.top > innerHeight * 2) continue
    const style = getComputedStyle(el)
    if (style.visibility === 'hidden' || style.display === 'none' || el.disabled) continue
    const type = (el.getAttribute('type') || '').toLowerCase()
    const secret = type === 'password' || el.hasAttribute('data-zz-secret')
    const raw = el.getAttribute('aria-label') || (secret ? '' : el.innerText || el.value) ||
      el.getAttribute('placeholder') || el.getAttribute('title') || el.getAttribute('alt') ||
      el.getAttribute('name') || (secret ? 'senha' : '')
    index += 1
    el.setAttribute('data-zz', String(index))
    elements.push({
      index, tag: el.tagName.toLowerCase(), kind: type || el.getAttribute('role') || null,
      label: String(raw).replace(/\\s+/g, ' ').trim().slice(0, 80),
      visible: box.top >= 0 && box.bottom <= innerHeight,
      cx: Math.round((box.left + box.width / 2) / Math.max(1, innerWidth) * 1000) / 1000,
      cy: Math.round((box.top + box.height / 2) / Math.max(1, innerHeight) * 1000) / 1000,
    })
  }
  let text = (document.body ? document.body.innerText : '')
  if (shadowText.length) text += '\\n' + shadowText.join('\\n')
  text = text.replace(/\\n{3,}/g, '\\n\\n')
  const textLimit = 12000
  const textTruncated = text.length > textLimit
  // A roda atua no centro da tela. Um painel sob o cursor pode rolar no lugar do documento.
  const root = document.scrollingElement || document.documentElement
  let scrollTarget = document.elementFromPoint(innerWidth / 2, innerHeight / 2)
  while (scrollTarget && scrollTarget !== root) {
    if (/^(auto|scroll)$/.test(getComputedStyle(scrollTarget).overflowY) &&
        scrollTarget.scrollHeight > scrollTarget.clientHeight) break
    scrollTarget = scrollTarget.parentElement
  }
  scrollTarget ||= root
  let viewportText = ''
  if (textTruncated && document.body) {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
    const range = document.createRange()
    for (let i = 0; i < 5000 && walker.nextNode() && viewportText.length < 3500; i++) {
      const node = walker.currentNode
      if (!node.data.trim() || !node.parentElement ||
          /^(SCRIPT|STYLE|NOSCRIPT)$/.test(node.parentElement.tagName) ||
          getComputedStyle(node.parentElement).visibility !== 'visible') continue
      range.selectNodeContents(node)
      const box = range.getBoundingClientRect()
      if (box.width && box.height && box.bottom > 0 && box.top < innerHeight &&
          box.right > 0 && box.left < innerWidth) viewportText += node.data.trim().slice(0, 3500) + '\\n'
    }
  }
  let canvasArea = 0
  for (const c of document.querySelectorAll('canvas')) {
    const b = c.getBoundingClientRect()
    canvasArea += b.width * b.height
  }
  const list = document.querySelector('[role=list],[role=grid],[role=tree]')
  const virtualized = !!list && list.scrollHeight > list.clientHeight * 1.5
  const spa = !!document.querySelector('#root,#app,[data-reactroot],#__next,[ng-version]')
  const render = canvasArea > innerWidth * innerHeight * 0.5 ? 'canvas'
    : sawShadow ? 'shadow' : virtualized ? 'virtualized'
    : document.querySelector('iframe') ? 'iframe' : spa ? 'spa' : 'static'
  return {
    url: location.href, title: document.title, text: text.slice(0, textLimit), elements, render,
    viewport_text: viewportText.slice(0, 3500), text_truncated: textTruncated,
    scroll_y: Math.max(0, Math.round(scrollTarget.scrollTop)),
    scroll_max_y: Math.max(0, scrollTarget.scrollHeight - scrollTarget.clientHeight),
  }
}"""

async def settle(page: Page) -> None:
    with contextlib.suppress(PlaywrightError, TimeoutError):
        await page.wait_for_load_state("domcontentloaded", timeout=8_000)
    await asyncio.sleep(0.6)


APP_LOAD_SECONDS = float(os.getenv("BROWSER_APP_LOAD_SECONDS", "25"))


async def app_state(page: Page) -> str | None:
    """Apps lentos (WhatsApp Web) mostram uma tela de carregamento por vários segundos, que o
    bot confundia com "precisa ler o QR code". Espera o app decidir e diz o estado de verdade."""
    check = next((item for item in APP_CHECKS.values() if item.probe and on_host(page, item.host)), None)
    if check is None:
        return None
    state = await wait_probe(page, check, APP_LOAD_SECONDS)
    return {"ready": "logged_in", "login": "login_required"}.get(state or "", "loading")


async def snapshot(session: Session) -> dict[str, Any]:
    page = session.page
    if page is None or page.is_closed():
        return {"url": "", "title": "", "text": "", "elements": []}
    await settle(page)
    state = await app_state(page)
    for _ in range(2):
        with contextlib.suppress(PlaywrightError):
            result = await page.evaluate(SNAPSHOT_JS)
            if isinstance(result, dict):
                if state:
                    result["app_state"] = state
                session.last_elements = result.get("elements") or []
                if session.want_look:
                    session.want_look = False
                    with contextlib.suppress(PlaywrightError, TimeoutError):
                        shot = await site_login.screenshot(page, type="jpeg", quality=55, timeout=10_000)
                        result["screenshot"] = base64.b64encode(shot).decode()
                return result
        await asyncio.sleep(1)
    return {"url": page.url, "title": "", "text": "", "elements": []}


CURSOR_JS = """() => {
  if (document.getElementById('zaizai-cursor-host')) return
  const host = document.createElement('div')
  host.id = 'zaizai-cursor-host'
  host.style.cssText = 'position:fixed;left:0;top:0;width:0;height:0;z-index:2147483647;pointer-events:none;'
  const shadow = host.attachShadow({mode: 'closed'})
  shadow.innerHTML = '<div id="c" style="position:fixed;left:0;top:0;width:20px;height:20px;transform:translate(-2px,-2px);transition:transform .18s ease-out;will-change:transform">' +
    '<svg width="20" height="20" viewBox="0 0 20 20"><path d="M3 1 L17 10 L10 12 L13 19 L10.5 20 L7.5 13 L3 17 Z" fill="white" stroke="black" stroke-width="1.2"/></svg></div>'
  document.documentElement.appendChild(host)
  const cursor = shadow.getElementById('c')
  const move = (x, y) => { cursor.style.transform = `translate(${x - 2}px, ${y - 2}px)` }
  window.addEventListener('mousemove', event => move(event.clientX, event.clientY), {passive: true})
  window.addEventListener('mousedown', () => { cursor.style.opacity = '.55' })
  window.addEventListener('mouseup', () => { cursor.style.opacity = '1' })
  move(window.innerWidth / 2, window.innerHeight / 2)
}"""


async def ensure_cursor(page: Page) -> None:
    """Cursor visível na transmissão: o Chromium headless não desenha o do sistema,
    então um overlay (shadow DOM) segue os mousemove reais do agente e da pessoa."""
    with contextlib.suppress(PlaywrightError, TimeoutError):
        await page.evaluate(CURSOR_JS)


async def human_move(page: Page, session: "Session", x: float, y: float) -> None:
    """Leva o mouse até o alvo numa trajetória levemente curva, em velocidade de gente, e pousa."""
    sx, sy = getattr(session, "mouse", (VIEWPORT["width"] / 2, VIEWPORT["height"] / 2))
    dist = max(abs(x - sx), abs(y - sy))
    steps = max(6, min(24, int(dist / 40)))
    px, py = -(y - sy), (x - sx)
    norm = max(1.0, math.hypot(px, py))
    bend = random.uniform(-0.12, 0.12) * dist
    for i in range(1, steps + 1):
        t = i / steps
        ease = t * t * (3 - 2 * t)
        arc = math.sin(math.pi * t) * bend
        jx = random.uniform(-1.5, 1.5) if i < steps else 0.0
        jy = random.uniform(-1.5, 1.5) if i < steps else 0.0
        await page.mouse.move(sx + (x - sx) * ease + px / norm * arc + jx,
                              sy + (y - sy) * ease + py / norm * arc + jy)
        await asyncio.sleep(random.uniform(0.008, 0.022))
    await page.mouse.move(x, y)
    session.mouse = (x, y)
    await asyncio.sleep(random.uniform(0.09, 0.22))


HEAL_JS = """(target) => {
  const selector = 'a[href],button,input:not([type=hidden]),textarea,select,summary,' +
    '[role=button],[role=link],[role=textbox],[role=tab],[role=menuitem],[role=option],' +
    '[role=checkbox],[role=combobox],[role=searchbox],[contenteditable=""],[contenteditable=true],' +
    '[role=listitem],[role=row],[role=gridcell],[role=treeitem],[role=article]'
  const norm = (value) => String(value || '').replace(/\\s+/g, ' ').trim().toLowerCase()
  const wanted = norm(target.label)
  const head = wanted.slice(0, 30)
  let best = null
  let bestScore = 0
  const consider = (el) => {
    const box = el.getBoundingClientRect()
    if (box.width < 2 || box.height < 2) return
    const style = getComputedStyle(el)
    if (style.visibility === 'hidden' || style.display === 'none' || el.disabled) return
    const type = (el.getAttribute('type') || '').toLowerCase()
    const secret = type === 'password' || el.hasAttribute('data-zz-secret')
    const raw = el.getAttribute('aria-label') || (secret ? '' : el.innerText || el.value) ||
      el.getAttribute('placeholder') || el.getAttribute('title') || el.getAttribute('alt') ||
      el.getAttribute('name') || ''
    const label = norm(raw)
    let score = 0
    if (wanted && label === wanted) score = 4
    else if (wanted && head && label.startsWith(head)) score = 3
    else if (wanted && head && label.includes(head)) score = 2
    else if (wanted && wanted.includes(label) && label.length >= 8) score = 1
    if (score === 0) return
    if (target.tag && el.tagName.toLowerCase() === target.tag) score += 0.5
    const kind = type || el.getAttribute('role') || ''
    if (target.kind && kind === target.kind) score += 0.5
    const visible = box.top >= 0 && box.bottom <= innerHeight ? 0.5 : 0
    if (score + visible > bestScore) { bestScore = score + visible; best = el }
  }
  const collect = (root) => {
    for (const el of root.querySelectorAll('*')) {
      if (el.shadowRoot) collect(el.shadowRoot)
      if (el.matches(selector)) consider(el)
    }
  }
  collect(document)
  if (!best) return false
  for (const old of document.querySelectorAll('[data-zz="' + target.index + '"]')) {
    if (old !== best) old.removeAttribute('data-zz')
  }
  best.setAttribute('data-zz', String(target.index))
  return true
}"""


async def resolve_target(session: Session, page: Page, index: int):
    """Localiza o alvo do passo autocurando pelo rótulo do snapshot (índice sozinho é frágil:
    listas virtualizadas re-renderizam entre o snapshot e o clique)."""
    expected = None
    if 0 < index <= len(session.last_elements):
        candidate = session.last_elements[index - 1]
        if int(candidate.get("index", -1)) == index:
            expected = candidate
    if expected is not None:
        with contextlib.suppress(PlaywrightError, TimeoutError):
            await page.evaluate(HEAL_JS, {
                "index": index,
                "tag": str(expected.get("tag") or ""),
                "kind": str(expected.get("kind") or ""),
                "label": str(expected.get("label") or ""),
            })
    locator = page.locator(f'[data-zz="{index}"]').first
    if await locator.count() == 0:
        return None
    with contextlib.suppress(PlaywrightError, TimeoutError):
        await locator.wait_for(state="visible", timeout=5_000)
    return locator


async def visible_box(locator) -> dict[str, float] | None:
    """Auto-wait à la Playwright: espera o elemento ficar visível/estável antes de agir."""
    for _ in range(4):
        with contextlib.suppress(PlaywrightError, TimeoutError):
            await locator.scroll_into_view_if_needed(timeout=1_500)
        with contextlib.suppress(PlaywrightError, TimeoutError):
            box = await locator.bounding_box(timeout=1_500)
            if box is not None and box["width"] >= 2 and box["height"] >= 2:
                return box
        await asyncio.sleep(0.3)
    return None


async def page_fingerprint(page: Page) -> str:
    with contextlib.suppress(PlaywrightError, TimeoutError):
        text = await page.evaluate("() => (document.body ? document.body.innerText.slice(0, 6000) : '')")
        return str(text or "")
    return ""


async def wait_text_change(page: Page, before: str) -> None:
    """Depois de um clique, espera a página assentar (SPA abrindo conversa/painel) até ~3s."""
    for _ in range(10):
        await asyncio.sleep(0.3)
        if await page_fingerprint(page) != before:
            return


async def act(session: Session, step: dict[str, Any]) -> str | None:
    """Executa um passo do agente como uma pessoa: mouse até o alvo, clique, espera assentar."""
    page = session.page
    if page is None or page.is_closed():
        return "Nenhuma aba aberta."
    await ensure_cursor(page)
    kind = step.get("do")
    try:
        if kind == "navigate":
            url = normalize_url(str(step.get("url", "")))
            if url is None:
                return "Endereço não permitido."
            await page.goto(url, wait_until="commit", timeout=25_000)
        elif kind == "click":
            index = int(number(step.get("index"), 1, 500))
            target = await resolve_target(session, page, index)
            if target is None:
                return "Não encontrei o elemento na tela."
            box = await visible_box(target)
            if box is None:
                return "O elemento não está visível."
            before = await page_fingerprint(page)
            x = box["x"] + box["width"] / 2 + random.uniform(-2, 2)
            y = box["y"] + box["height"] / 2 + random.uniform(-2, 2)
            await human_move(page, session, x, y)
            await page.mouse.down()
            await asyncio.sleep(random.uniform(0.05, 0.12))
            await page.mouse.up()
            await wait_text_change(page, before)
        elif kind == "click_xy":
            x = number(step.get("x"), 0, 1) * VIEWPORT["width"]
            y = number(step.get("y"), 0, 1) * VIEWPORT["height"]
            before = await page_fingerprint(page)
            await human_move(page, session, x, y)
            await page.mouse.down()
            await asyncio.sleep(random.uniform(0.05, 0.12))
            await page.mouse.up()
            await wait_text_change(page, before)
        elif kind == "look":
            session.want_look = True
        elif kind == "type":
            index = int(number(step.get("index"), 1, 500))
            target = await resolve_target(session, page, index)
            if target is None:
                return "Não encontrei o campo na tela."
            box = await visible_box(target)
            if box is not None:
                await human_move(page, session, box["x"] + box["width"] / 2,
                                 box["y"] + box["height"] / 2)
                await page.mouse.down()
                await asyncio.sleep(random.uniform(0.04, 0.09))
                await page.mouse.up()
            text = str(step.get("text", ""))[:4000]
            if len(text) > 300:
                # Texto longo entra de uma vez (como colar), sem Enter acidental nem minutos de tecla a tecla.
                await page.keyboard.insert_text(text)
            else:
                await page.keyboard.type(text, delay=random.uniform(45, 95))
            if step.get("submit"):
                await asyncio.sleep(random.uniform(0.2, 0.4))
                await page.keyboard.press("Enter")
        elif kind == "key":
            key = str(step.get("key", ""))
            if not re.fullmatch(r"[A-Za-z0-9+]{1,40}", key):
                return "Tecla inválida."
            await asyncio.sleep(random.uniform(0.08, 0.2))
            await page.keyboard.press(key)
        elif kind == "scroll":
            cx, cy = VIEWPORT["width"] / 2, VIEWPORT["height"] / 2
            await page.mouse.move(cx, cy)
            session.mouse = (cx, cy)
            total = -650 if step.get("direction") == "up" else 650
            for part in (0.5, 0.3, 0.2):
                await page.mouse.wheel(0, total * part)
                await asyncio.sleep(random.uniform(0.12, 0.3))
        elif kind == "login":
            if problem := await site_login.login(page, step):
                return problem
        elif kind == "wait":
            await asyncio.sleep(random.uniform(1.5, 2.5))
        else:
            return "Passo desconhecido."
    except PlaywrightError as exc:
        return "A página demorou para responder." if "Timeout" in str(exc) \
            else "O navegador não conseguiu concluir esse passo."
    await settle(page)
    return None


# ---------------------------------------------------------------- verificação periódica
#
# O navegador do bot não fica ligado o tempo todo: o worker liga de tempos em tempos só para ver
# se algo mudou (um app conectado ou qualquer site) e desliga de novo. A leitura não usa IA nem
# abre conversa nenhuma: o que estava não lido continua não lido para a pessoa.


@dataclass(frozen=True)
class AppCheck:
    url: str
    # Uma aba já aberta neste host é reaproveitada sem recarregar.
    host: str
    # Domínio e cookies de login: sem nenhum deles no perfil, o app pede login e o navegador
    # nem precisa ligar.
    domain: str = ""
    cookies: frozenset[str] = frozenset()
    # JS que devolve "ready" (logado), "login" ou null, para apps que montam a tela devagar.
    probe: str | None = None
    # JS que devolve os itens não lidos: [{name, unread, preview}].
    items: str | None = None
    # Site qualquer: a novidade é texto novo na página, não um contador.
    site: bool = False


WHATSAPP_PROBE = """() => {
  if (document.querySelector('#pane-side')) return 'ready'
  if (document.querySelector('[data-ref] canvas, canvas[aria-label], [data-testid="qrcode"]'))
    return 'login'
  return null
}"""

WHATSAPP_CHATS = """() => {
  const rows = document.querySelectorAll('#pane-side [role="listitem"], #pane-side [role="row"]')
  const found = []
  for (const row of rows) {
    if (found.length >= 10) break
    let unread = 0
    for (const badge of row.querySelectorAll('span[aria-label]')) {
      const label = badge.getAttribute('aria-label') || ''
      const match = label.match(/(\\d+)\\s+(mensage|unread)/i) ||
        (/(não lida|unread)/i.test(label) && (badge.innerText || '').match(/(\\d+)/))
      if (match) { unread = Number(match[1]); break }
    }
    if (!unread) continue
    const titles = [...row.querySelectorAll('span[title]')].map(span => span.getAttribute('title'))
    const name = (titles[0] || (row.innerText || '').split('\\n')[0] || '').trim()
    const preview = (titles.length > 1 ? titles[titles.length - 1] : '') || ''
    found.push({ name: name.slice(0, 80), unread, preview: preview.replace(/\\s+/g, ' ').slice(0, 200) })
  }
  return found
}"""

APP_CHECKS: dict[str, AppCheck] = {
    "whatsapp": AppCheck(
        "https://web.whatsapp.com/", "web.whatsapp.com",
        probe=WHATSAPP_PROBE, items=WHATSAPP_CHATS,
    ),
    "instagram": AppCheck(
        "https://www.instagram.com/direct/inbox/", "www.instagram.com",
        "instagram.com", frozenset({"sessionid"}),
    ),
    "linkedin": AppCheck(
        "https://www.linkedin.com/messaging/", "www.linkedin.com",
        "linkedin.com", frozenset({"li_at"}),
    ),
    "x": AppCheck("https://x.com/notifications", "x.com", "x.com", frozenset({"auth_token"})),
    "facebook": AppCheck(
        "https://www.facebook.com/notifications", "www.facebook.com",
        "facebook.com", frozenset({"c_user"}),
    ),
    "tiktok": AppCheck(
        "https://www.tiktok.com/messages", "www.tiktok.com", "tiktok.com", frozenset({"sessionid"}),
    ),
    "gmail": AppCheck(
        "https://mail.google.com/mail/u/0/#inbox", "mail.google.com",
        "google.com", frozenset({"SID", "__Secure-1PSID"}),
    ),
}
# Quase todo app põe as não lidas no título: "(3) WhatsApp", "Caixa de entrada (12) - Gmail".
COUNTER = re.compile(r"\((\d{1,5})\+?\)")
LOGIN_URL = re.compile(
    r"/(login|signin|sign_in|accounts/login|i/flow/login|checkpoint)\b|//accounts\.google\.com/",
    re.IGNORECASE,
)
MAX_LINES = 400
SITE_TEXT_JS = "() => document.body ? document.body.innerText : ''"


def unread_from_title(title: str) -> int:
    """Não lidas pelo título da aba. Sem número, 0."""
    match = COUNTER.search(title or "")
    return int(match.group(1)) if match else 0


def page_lines(text: str) -> list[str]:
    """Linhas de texto da página, sem repetição, para achar o que é novo entre conferências."""
    lines: list[str] = []
    seen: set[str] = set()
    for raw in (text or "").splitlines():
        line = " ".join(raw.split())[:300]
        if len(line) < 3 or line in seen:
            continue
        seen.add(line)
        lines.append(line)
        if len(lines) >= MAX_LINES:
            break
    return lines


def site_check(url: str) -> AppCheck | None:
    """Qualquer site HTTPS público que a pessoa quiser que o bot confira."""
    if not url.lower().startswith("https://"):
        return None
    normalized = normalize_url(url)
    if normalized is None:
        return None
    return AppCheck(normalized, (urlsplit(normalized).hostname or "").lower(), site=True)


def has_login(cookies: list[dict[str, Any]], check: AppCheck) -> bool:
    return any(
        cookie.get("name") in check.cookies
        and (
            (host := str(cookie.get("domain", "")).lstrip(".").lower()) == check.domain
            or host.endswith("." + check.domain)
        )
        for cookie in cookies
    )


def on_host(page: Page, host: str) -> bool:
    try:
        return (urlsplit(page.url).hostname or "").lower() == host
    except ValueError:
        return False


async def wait_probe(page: Page, check: AppCheck, timeout: float) -> str | None:
    if check.probe is None:
        with contextlib.suppress(PlaywrightError):
            await page.wait_for_load_state("domcontentloaded", timeout=timeout * 1000)
        # Apps de página única continuam carregando depois do DOM: espera a rede acalmar.
        with contextlib.suppress(PlaywrightError):
            await page.wait_for_load_state("networkidle", timeout=min(timeout, 8) * 1000)
        await asyncio.sleep(1)
        return "login" if LOGIN_URL.search(page.url) else "ready"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with contextlib.suppress(PlaywrightError):
            state = await page.evaluate(check.probe)
            if state in {"ready", "login"}:
                return str(state)
        await asyncio.sleep(0.5)
    return None


async def run_check(session: Session, check: AppCheck, timeout: float) -> dict[str, Any]:
    # Um site sempre é lido de novo; um app aberto numa aba já está atualizado.
    page = None if check.site else next(
        (tab for tab in session.pages() if on_host(tab, check.host)), None
    )
    temporary: Page | None = None
    if page is None:
        if session.viewers or session.agent is not None:
            # Alguém está usando o navegador: não muda a aba dessa pessoa. Fica para depois.
            return {"status": "busy"}
        current = session.page if session.page and not session.page.is_closed() else None
        if current is not None and current.url in {"", "about:blank"}:
            page = current
        else:
            # Não troca a página que a pessoa deixou aberta: usa uma aba só para conferir.
            page = await session.context.new_page()
            temporary = page
        await page.goto(check.url, wait_until="commit", timeout=timeout * 1000)
    try:
        return await read_app(page, check, timeout)
    finally:
        if temporary is not None and not temporary.is_closed():
            with contextlib.suppress(PlaywrightError):
                await temporary.close()


async def read_app(page: Page, check: AppCheck, timeout: float) -> dict[str, Any]:
    state = await wait_probe(page, check, timeout)
    if state is None:
        return {"status": "timeout"}
    if state == "login":
        return {"status": "needs_login"}
    title = ""
    if check.site:
        with contextlib.suppress(PlaywrightError):
            title = await page.title()
        text: Any = ""
        with contextlib.suppress(PlaywrightError):
            text = await page.evaluate(SITE_TEXT_JS)
        return {
            "status": "ok", "unread": 0, "title": title[:200],
            "lines": page_lines(text if isinstance(text, str) else ""),
        }
    # O título só ganha o contador um instante depois de a tela aparecer.
    for _ in range(4):
        with contextlib.suppress(PlaywrightError):
            title = await page.title()
        if unread_from_title(title):
            break
        await asyncio.sleep(0.5)
    unread = unread_from_title(title)
    result: dict[str, Any] = {"status": "ok", "unread": unread}
    if unread > 0:
        if check.items:
            items: Any = []
            with contextlib.suppress(PlaywrightError):
                items = await page.evaluate(check.items)
            result["items"] = items if isinstance(items, list) else []
        else:
            # Sem leitor próprio: o texto da tela vai para a triagem entender o que chegou.
            text = ""
            with contextlib.suppress(PlaywrightError):
                text = await page.evaluate(SITE_TEXT_JS)
            result["text"] = "\n".join(page_lines(text if isinstance(text, str) else ""))[:4000]
    return result


playwright: Playwright | None = None
sessions: dict[str, Session] = {}
opening = asyncio.Lock()
egress_proxy = os.getenv("BROWSER_EGRESS_PROXY", "")


async def block_internal(route: Route) -> None:
    await route.abort("blockedbyclient")


async def close_session(key: str, *, strict: bool = False) -> None:
    session = sessions.get(key)
    if session is None:
        return
    try:
        await session.context.close()
    except PlaywrightError:
        if strict:
            raise
    sessions.pop(key, None)


def retired_marker(key: str) -> Path:
    return PROFILE_DIR / ".retired" / key


LEGACY_PROFILE_ROOT = Path(os.getenv("LEGACY_PROFILE_ROOT", "/legacy-profiles"))


def profile_path(key: str) -> Path:
    """Pasta do perfil de um bot. A chave é sempre um UUID: nada de caminho vindo de fora."""
    return PROFILE_DIR / str(UUID(key))


def adopt_legacy_profile(profile: Path) -> None:
    """Primeira subida como máquina própria: copia o perfil do serviço único, se houver.

    O volume antigo (browser-profiles) é montado read-only em LEGACY_PROFILE_ROOT
    pelo supervisor; perfil novo vazio com pasta legada correspondente recebe a
    cópia inteira (logins/cookies preservados), e a legada nunca é apagada daqui.
    """
    if profile.exists() and any(profile.iterdir()):
        return
    legacy = LEGACY_PROFILE_ROOT / profile.name
    if legacy.is_dir() and any(legacy.iterdir()):
        shutil.copytree(legacy, profile, dirs_exist_ok=True)
        logger.info("perfil migrado do serviço único bot=%s", profile.name)


def clear_stale_locks(profile: Path) -> None:
    # Só chamado sob `opening`, quando este serviço não tem o perfil aberto.
    for name in STALE_LOCKS:
        lock = profile / name
        if lock.is_symlink() or lock.exists():
            lock.unlink(missing_ok=True)


def discard_profile(key: str) -> None:
    """Tira o perfil do lugar de uma vez e só então apaga.

    Se a remoção falhar no meio, o que sobra fica em .trash e nunca é reaberto como perfil
    meio apagado do bot.
    """
    folder = profile_path(key)
    if not folder.exists():
        return
    trash = PROFILE_DIR / ".trash"
    trash.mkdir(exist_ok=True)
    target = trash / f"{key}-{time.time_ns()}"
    folder.rename(target)
    shutil.rmtree(target, ignore_errors=True)


def empty_trash() -> None:
    trash = PROFILE_DIR / ".trash"
    if trash.is_dir():
        for leftover in trash.iterdir():
            shutil.rmtree(leftover, ignore_errors=True)


async def session_alive(session: Session) -> bool:
    """O Chromium desta sessão ainda responde?

    Se o processo morreu (OOM, crash), o objeto continua no cache e devolver a
    sessão assim fazia o painel ficar para sempre em "Abrindo o navegador…",
    sem quadro nenhum: ninguém reabria o perfil. A sonda é um título de aba,
    leitura barata que só falha quando o navegador já era.
    """
    page = session.page
    if page is None or page.is_closed():
        return False
    try:
        await asyncio.wait_for(page.title(), 2)
    except (PlaywrightError, TimeoutError):
        return False
    return True


async def get_session(key: str) -> Session:
    async with opening:
        if retired_marker(key).exists():
            raise Retired
        if key in sessions:
            cached = sessions[key]
            if await session_alive(cached):
                return cached
            logger.warning("sessão de navegador morta descartada bot=%s; abrindo de novo", key)
            await close_session(key)
        if len(sessions) >= MAX_SESSIONS:
            idle = sorted(
                (s for s in sessions.values() if not s.in_use()),
                key=lambda s: s.last_used,
            )
            if not idle:
                raise Busy
            await close_session(idle[0].key)
        assert playwright is not None
        profile = profile_path(key)
        await asyncio.to_thread(adopt_legacy_profile, profile)
        await asyncio.to_thread(clear_stale_locks, profile)
        # Porta CDP por bot: o motor browser-use (opcional) conecta ao MESMO Chromium que o
        # painel transmite, compartilhando login/cookies com a tela ao vivo.
        cdp_port = 9222 + (zlib.crc32(key.encode()) % 1000)

        async def launch() -> BrowserContext:
            return await playwright.chromium.launch_persistent_context(  # type: ignore[union-attr]
                str(profile),
                headless=True,
                # Sem downloads: iriam para uma pasta temporária que some quando o navegador fecha.
                accept_downloads=False,
                viewport=VIEWPORT,
                user_agent=USER_AGENT,
                locale="pt-BR",
                timezone_id="America/Sao_Paulo",
                proxy={"server": egress_proxy, "bypass": "<-loopback>"},
                args=[
                    "--disable-blink-features=AutomationControlled", "--disable-dev-shm-usage",
                    "--disable-quic", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                    f"--remote-debugging-port={cdp_port}",
                    *LIGHT_ARGS,
                ],
            )

        try:
            context = await launch()
        except PlaywrightError:
            # Perfil meio-liberado de um Chromium que acabou de cair (trava velha,
            # processo ainda encerrando): limpa as travas e tenta mais uma vez.
            await asyncio.to_thread(clear_stale_locks, profile)
            await asyncio.sleep(1)
            context = await launch()
        try:
            await context.route(is_internal, block_internal)
            session = Session(key, context)
            session.cdp_url = f"http://127.0.0.1:{cdp_port}"
            context.on("page", lambda page: asyncio.create_task(session.opened(page)))
            context.on("close", lambda _: sessions.pop(key, None))
            page = context.pages[0] if context.pages else await context.new_page()
            await session.attach(page)
        except BaseException:
            # Sem fechar, o Chromium vazava aberto segurando o perfil — e toda
            # tentativa seguinte de abrir este bot falhava para sempre.
            with contextlib.suppress(PlaywrightError):
                await context.close()
            sessions.pop(key, None)
            raise
        sessions[key] = session
        return session


def stored_cookies(profile: Path) -> list[dict[str, str]]:
    database = profile / "Default" / "Cookies"
    if not database.exists():
        return []
    now = int((time.time() + CHROME_EPOCH_OFFSET) * 1_000_000)
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "Cookies"
        shutil.copyfile(database, copy)
        with contextlib.closing(sqlite3.connect(copy)) as conn:
            rows = conn.execute(
                "SELECT host_key, name FROM cookies WHERE expires_utc = 0 OR expires_utc > ?", (now,)
            ).fetchall()
    return [{"domain": host, "name": name} for host, name in rows]


async def expire_stale_agent(session: Session) -> bool:
    """Encerra o modo agente abandonado: worker morto não chama mais a API, mas
    `session.agent` continuava marcado — a sessão nunca fechava (in_use) e o bot
    ficava travado, sem aceitar tarefa nova. Pausado esperando a pessoa, não expira.
    """
    agent = session.agent
    if not agent or agent.get("paused") or session.viewers or session.checking:
        return False
    if time.monotonic() - session.last_used < AGENT_STALE_SECONDS:
        return False
    logger.warning("agente sem contato encerrado bot=%s ocioso há %ss",
                   session.key, int(time.monotonic() - session.last_used))
    session.agent = None
    session.last_used = time.monotonic()
    await session.publish()
    return True


async def reaper() -> None:
    while True:
        await asyncio.sleep(60)
        limit = time.monotonic() - IDLE_SECONDS
        for session in list(sessions.values()):
            await expire_stale_agent(session)
            if not session.in_use() and session.last_used < limit:
                logger.info("sessão ociosa encerrada bot=%s ociosa há %ss",
                            session.key, int(time.monotonic() - session.last_used))
                await close_session(session.key)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    global playwright, egress_proxy
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(PROFILE_DIR, 0o700)
    await asyncio.to_thread(empty_trash)
    local_proxy = None
    if not egress_proxy:
        local_proxy = await start_egress("127.0.0.1", 0)
        egress_proxy = f"http://127.0.0.1:{local_proxy.sockets[0].getsockname()[1]}"
    playwright = await async_playwright().start()
    task = asyncio.create_task(reaper())
    try:
        yield
    finally:
        task.cancel()
        for key in list(sessions):
            await close_session(key)
        await playwright.stop()
        if local_proxy:
            local_proxy.close()
            await local_proxy.wait_closed()
            egress_proxy = ""


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def require_token(token: str | None) -> None:
    if not token_ok(token):
        raise HTTPException(401, "Token inválido.")


@app.get("/health")
async def health() -> dict[str, Any]:
    now = time.monotonic()
    return {
        "status": "ok",
        "sessions": len(sessions),
        "max": MAX_SESSIONS,
        "idle_seconds": IDLE_SECONDS,
        "session_detail": [
            {"bot_id": session.key, "idle_for": int(now - session.last_used),
             "in_use": session.in_use()}
            for session in sessions.values()
        ],
    }


@app.get("/profiles/{bot_id}")
async def profile(bot_id: UUID, x_browser_token: str | None = Header(None)) -> dict[str, Any]:
    require_token(x_browser_token)
    session = sessions.get(str(bot_id))
    if session is not None:
        cookies = [
            {"domain": cookie.get("domain", ""), "name": cookie.get("name", "")}
            for cookie in await session.context.cookies()
        ]
    else:
        cookies = await asyncio.to_thread(stored_cookies, profile_path(str(bot_id)))
    return {
        "running": session is not None,
        "has_profile": profile_path(str(bot_id)).is_dir(),
        "cookies": cookies,
    }


@app.delete("/profiles/{bot_id}", status_code=204)
async def delete_profile(
    bot_id: UUID, x_browser_token: str | None = Header(None), retire: bool = False
) -> None:
    require_token(x_browser_token)
    key = str(bot_id)
    async with opening:
        try:
            if retire:
                marker = retired_marker(key)
                marker.parent.mkdir(exist_ok=True)
                marker.touch()
            await close_session(key, strict=True)
            await asyncio.to_thread(discard_profile, key)
        except (PlaywrightError, OSError) as exc:
            logger.warning("Falha ao apagar o perfil %s", key, exc_info=True)
            raise HTTPException(503, "Não foi possível encerrar e apagar o navegador do bot.") from exc


async def agent_session(bot_id: UUID, token: str | None) -> Session:
    require_token(token)
    try:
        return await get_session(str(bot_id))
    except Retired as exc:
        raise HTTPException(410, "O bot foi excluído.") from exc
    except Busy as exc:
        raise HTTPException(429, "Limite de navegadores abertos.") from exc
    except PlaywrightError as exc:
        raise HTTPException(502, "O navegador não abriu.") from exc


def running_agent(bot_id: UUID, token: str | None) -> Session:
    require_token(token)
    session = sessions.get(str(bot_id))
    if session is None or session.agent is None:
        raise HTTPException(404, "O bot não está usando o navegador.")
    session.last_used = time.monotonic()
    return session


@app.post("/sessions/{bot_id}/agent")
async def agent_start(
    bot_id: UUID, body: dict[str, Any], x_browser_token: str | None = Header(None)
) -> dict[str, Any]:
    session = await agent_session(bot_id, x_browser_token)
    if session.agent is not None:
        raise HTTPException(409, "O bot já está usando o navegador.")
    session.agent = {
        "name": str(body.get("name", "Bot"))[:48],
        "goal": str(body.get("goal", ""))[:500],
        "run_id": body.get("run_id") if isinstance(body.get("run_id"), int) else None,
        "step": "Começando…",
        "paused": False,
        "stopped": False,
    }
    session.last_used = time.monotonic()
    await session.publish()
    return session.agent


@app.post("/sessions/{bot_id}/check")
async def check_app(
    bot_id: UUID, body: dict[str, Any], x_browser_token: str | None = Header(None)
) -> dict[str, Any]:
    """Liga o navegador do bot, vê se um app ou site tem novidade e desliga de novo.

    Body: {"app": "whatsapp"} (um dos APP_CHECKS) ou {"url": "https://..."} (qualquer site).
    Se o navegador já estava aberto (a pessoa ou o bot usando), continua aberto: quem fecha é o
    reaper. O perfil fica no volume, então desligar não perde login nenhum.
    """
    require_token(x_browser_token)
    if body.get("url"):
        check = site_check(str(body["url"])[:2048])
        if check is None:
            raise HTTPException(400, "Endereço não permitido.")
    else:
        check = APP_CHECKS.get(str(body.get("app", "")))
        if check is None:
            raise HTTPException(400, "App sem verificação.")
    timeout = number(body.get("timeout", CHECK_TIMEOUT), 5, 120)
    key = str(bot_id)
    if retired_marker(key).exists():
        raise HTTPException(410, "O bot foi excluído.")
    was_open = key in sessions
    if not was_open and check.cookies:
        # Sem o cookie de login no perfil, nem liga o navegador: o app ia pedir login.
        stored = await asyncio.to_thread(stored_cookies, profile_path(key))
        if not has_login(stored, check):
            return {"status": "needs_login", "closed": True}
    session = await agent_session(bot_id, x_browser_token)
    if session.checking:
        raise HTTPException(409, "Já estou conferindo esse navegador.")
    session.checking = True
    try:
        result = await run_check(session, check, timeout)
    except PlaywrightError as exc:
        logger.warning("Falha na verificação de %s: %s", key, exc)
        result = {"status": "timeout" if "Timeout" in str(exc) else "error"}
    finally:
        session.checking = False
        session.last_used = time.monotonic()
    if not was_open and not session.in_use():
        async with opening:
            if sessions.get(key) is session and not session.in_use():
                await close_session(key)
    result["closed"] = key not in sessions
    return result


@app.get("/sessions/{bot_id}/agent")
async def agent_status(bot_id: UUID, x_browser_token: str | None = Header(None)) -> dict[str, Any]:
    return dict(running_agent(bot_id, x_browser_token).agent or {})


@app.post("/sessions/{bot_id}/agent/control")
async def agent_control(
    bot_id: UUID, body: dict[str, Any], x_browser_token: str | None = Header(None)
) -> dict[str, Any]:
    session = running_agent(bot_id, x_browser_token)
    state = session.agent or {}
    run_id = body.get("run_id")
    if run_id is None or run_id == state.get("run_id"):
        await session.control(body.get("command"))
    return dict(state)


@app.get("/sessions/{bot_id}/snapshot")
async def page_snapshot(bot_id: UUID, x_browser_token: str | None = Header(None)) -> dict[str, Any]:
    """Texto da aba aberta para o copiloto "Como respondo?". Não abre navegador novo."""
    require_token(x_browser_token)
    session = sessions.get(str(bot_id))
    if session is None:
        raise HTTPException(404, "O navegador do bot está fechado.")
    session.last_used = time.monotonic()
    return await snapshot(session)


@app.get("/sessions/{bot_id}/agent/snapshot")
async def agent_snapshot(
    bot_id: UUID, x_browser_token: str | None = Header(None)
) -> dict[str, Any]:
    return await snapshot(running_agent(bot_id, x_browser_token))


@app.get("/sessions/{bot_id}/agent/screenshot")
async def agent_screenshot(bot_id: UUID, x_browser_token: str | None = Header(None)) -> Response:
    session = running_agent(bot_id, x_browser_token)
    page = session.page
    if page is None or page.is_closed() or not page.url.startswith(("https://", "http://")):
        raise HTTPException(409, "Não há uma página aberta para capturar.")
    state = session.agent or {}
    if state.get("paused") or state.get("stopped"):
        raise HTTPException(409, "A navegação foi pausada ou interrompida.")
    try:
        pixels = await page.evaluate("""() => {
            const root = document.scrollingElement || document.documentElement;
            return Math.max(innerWidth, root.scrollWidth) * Math.max(innerHeight, root.scrollHeight);
        }""")
        if pixels > CAPTURE_MAX_PIXELS:
            raise HTTPException(413, "A página é grande demais para uma captura inteira.")
        image = await site_login.screenshot(
            page, full_page=True, scale="css", animations="disabled", timeout=12_000)
    except PlaywrightError as exc:
        raise HTTPException(502, "Não consegui capturar a página inteira.") from exc
    if state.get("paused") or state.get("stopped"):
        raise HTTPException(409, "A navegação foi pausada ou interrompida.")
    if len(image) > CAPTURE_MAX_BYTES:
        raise HTTPException(413, "A captura da página inteira excedeu 10 MB.")
    return Response(content=image, media_type="image/png")


@app.post("/sessions/{bot_id}/agent/act")
async def agent_act(
    bot_id: UUID, body: dict[str, Any], x_browser_token: str | None = Header(None)
) -> dict[str, Any]:
    session = running_agent(bot_id, x_browser_token)
    agent = session.agent or {}
    if agent.get("stopped"):
        return {"ok": False, "stopped": True}
    if agent.get("paused"):
        return {"ok": False, "paused": True}
    agent["step"] = str(body.get("label", ""))[:160] or "Trabalhando…"
    await session.publish()
    error = await act(session, body)
    return {"ok": error is None, "error": error}


@app.post("/sessions/{bot_id}/agent/engine")
async def agent_engine(
    bot_id: UUID, body: dict[str, Any], x_browser_token: str | None = Header(None)
) -> dict[str, Any]:
    """Motor browser-use (opcional, BROWSER_ENGINE=browser-use): roda o trabalho de navegação
    com percepção DOM+shadow+oclusão e retry do browser-use, no Chromium persistente do bot.
    Experimental: o legado (agent/act) continua o padrão."""
    require_token(x_browser_token)
    # A flag é lida do ambiente antes do import: imagem sem o motor opcional
    # responde 400/503 limpo, nunca um 500 por módulo ausente (BROWSER-1).
    if os.getenv("BROWSER_ENGINE", "legacy").strip().lower() != "browser-use":
        raise HTTPException(400, "BROWSER_ENGINE não está em browser-use.")
    try:
        from engine_browser_use import BrowserUseEngine, EngineError
    except ImportError as exc:
        raise HTTPException(503, "O motor opcional de navegação não está nesta imagem.") from exc
    session = await get_session(str(bot_id))
    goal = str(body.get("goal", ""))[:2000]
    if not goal:
        raise HTTPException(422, "Informe goal.")
    session.agent = {"goal": goal, "paused": False, "stopped": False, "step": "Iniciando motor…"}
    await session.publish()
    try:
        async with BrowserUseEngine(
            cdp_url=session.cdp_url,
            goal=goal,
            model=str(body.get("model", "")),
            base_url=str(body.get("base_url", "")),
            api_key=str(body.get("api_key", "")),
        ) as engine:
            async def pump() -> None:
                while session.agent and not session.agent.get("stopped"):
                    session.last_used = time.monotonic()
                    if engine.steps:
                        session.agent["step"] = engine.steps[-1][:160]
                        await session.publish()
                    await asyncio.sleep(0.5)

            task = asyncio.create_task(pump())
            try:
                result = await engine.run()
            finally:
                task.cancel()
            return {"ok": True, "result": result, "steps": engine.steps}
    except EngineError as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        session.agent = None
        await session.publish()


@app.delete("/sessions/{bot_id}/agent", status_code=204)
async def agent_finish(bot_id: UUID, x_browser_token: str | None = Header(None)) -> None:
    require_token(x_browser_token)
    session = sessions.get(str(bot_id))
    if session is not None and session.agent is not None:
        session.agent = None
        session.last_used = time.monotonic()
        await session.publish()


@app.websocket("/sessions/{bot_id}/stream")
async def stream(websocket: WebSocket, bot_id: UUID) -> None:
    if not token_ok(websocket.headers.get("x-browser-token")):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        session = await get_session(str(bot_id))
    except Retired:
        await websocket.close(code=1008, reason="O bot foi excluído.")
        return
    except Busy:
        await websocket.send_text(json.dumps({
            "type": "error",
            "message": "Limite de navegadores abertos. Feche o navegador de outro bot e tente de novo.",
        }))
        await websocket.close(code=1013)
        return
    except PlaywrightError:
        logger.exception("Falha ao abrir o perfil %s", bot_id)
        await websocket.send_text(json.dumps({"type": "error", "message": "O navegador não abriu."}))
        await websocket.close(code=1011)
        return

    queue: asyncio.Queue[str] = asyncio.Queue(maxsize=4)
    await session.watch(queue)
    queue.put_nowait(await session.state())
    if session.last_frame:
        queue.put_nowait(session.last_frame)

    async def send() -> None:
        while True:
            await websocket.send_text(await queue.get())

    sender = asyncio.create_task(send())
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                event = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            try:
                await session.handle(event)
            except PlaywrightError as exc:
                message = "A página demorou para responder." if "Timeout" in str(exc) \
                    else "O navegador não conseguiu concluir essa ação."
                session.broadcast(json.dumps({"type": "error", "message": message}))
    except WebSocketDisconnect:
        pass
    finally:
        sender.cancel()
        await session.unwatch(queue)
        session.last_used = time.monotonic()
