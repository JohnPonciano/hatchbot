"""Navegador isolado dos bots.

Cada bot tem um perfil Chromium persistente (cookies e logins próprios). A tela é transmitida
por CDP screencast e os eventos de mouse e teclado chegam pelo mesmo WebSocket. O serviço só
aceita chamadas da API, autenticadas por BROWSER_TOKEN; a API confere o dono do bot.
"""

import asyncio
import contextlib
import ipaddress
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from playwright.async_api import (
    BrowserContext,
    CDPSession,
    Page,
    Playwright,
    Route,
    async_playwright,
)
from playwright.async_api import Error as PlaywrightError

logger = logging.getLogger("browser")
PROFILE_DIR = Path(os.getenv("PROFILE_DIR", "/profiles"))
MAX_SESSIONS = int(os.getenv("BROWSER_MAX_SESSIONS", "3"))
MAX_TABS = int(os.getenv("BROWSER_MAX_TABS", "6"))
IDLE_SECONDS = int(os.getenv("BROWSER_IDLE_SECONDS", "600"))
VIEWPORT = {"width": 1280, "height": 800}
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
)
INTERNAL_HOSTS = {"localhost", "api", "browser", "db", "web", "worker", "bootstrap"}
KEY_PATTERN = re.compile(r"^[A-Za-z0-9+]{1,40}$")
BUTTONS = {"left", "right", "middle"}
CHROME_EPOCH_OFFSET = 11_644_473_600


class Busy(Exception):
    pass


def token_ok(value: str | None) -> bool:
    expected = os.getenv("BROWSER_TOKEN", "")
    return bool(expected) and secrets.compare_digest(value or "", expected)


def valid_key(key: str) -> bool:
    """Chave de sessão: UUID do bot ou user-<UUID do dono> (HanniBOT)."""
    if key.startswith("user-"):
        key = key[5:]
    try:
        UUID(key)
        return True
    except ValueError:
        return False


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
    return address.is_private or address.is_loopback or address.is_link_local


def normalize_url(raw: str) -> str | None:
    value = raw.strip()[:2048]
    if not value:
        return None
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", value):
        value = ("https://" + value) if "." in value and " " not in value \
            else "https://www.google.com/search?q=" + value.replace(" ", "+")
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or is_internal(value):
        return None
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
        self.viewers: set[asyncio.Queue[str]] = set()
        self.last_used = time.monotonic()
        self.last_frame: str | None = None
        self.switching = asyncio.Lock()
        self.tab_ids: dict[Page, int] = {}
        self.next_tab = 1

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
            await cdp.send("Page.startScreencast", {
                "format": "jpeg", "quality": 62,
                "maxWidth": VIEWPORT["width"], "maxHeight": VIEWPORT["height"],
            })
        await self.publish()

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

    async def control_navigate(self, raw_url: str) -> dict[str, str]:
        """Navegação pedida pelo bot (ferramenta), não pelo usuário."""
        url = normalize_url(raw_url)
        if url is None:
            raise ValueError("Endereço não permitido.")
        self.last_used = time.monotonic()
        page = self.page
        if page is None or page.is_closed():
            page = await self.context.new_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
        with contextlib.suppress(PlaywrightError, TimeoutError):
            await asyncio.wait_for(page.wait_for_load_state("load", timeout=8_000), 9)
        title = ""
        with contextlib.suppress(PlaywrightError, TimeoutError):
            title = await asyncio.wait_for(page.title(), 3)
        await self.publish()
        return {"url": page.url, "title": title[:120]}

    async def control_read(self) -> dict[str, str]:
        """Texto da página ativa para o bot ler (ex.: conferir se há login)."""
        self.last_used = time.monotonic()
        page = self.page
        if page is None or page.is_closed():
            raise ValueError("Nenhuma página aberta.")
        text = await page.inner_text("body", timeout=10_000)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n\s*\n+", "\n", text).strip()[:12000]
        title = ""
        with contextlib.suppress(PlaywrightError, TimeoutError):
            title = await asyncio.wait_for(page.title(), 3)
        return {"url": page.url, "title": title[:120], "text": text}

    async def handle(self, event: dict[str, Any]) -> None:
        self.last_used = time.monotonic()
        kind = event.get("type")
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


playwright: Playwright | None = None
sessions: dict[str, Session] = {}
opening = asyncio.Lock()


async def block_internal(route: Route) -> None:
    await route.abort("blockedbyclient")


async def close_session(key: str) -> None:
    session = sessions.pop(key, None)
    if session is not None:
        with contextlib.suppress(PlaywrightError):
            await session.context.close()


async def get_session(key: str) -> Session:
    async with opening:
        if key in sessions:
            return sessions[key]
        if len(sessions) >= MAX_SESSIONS:
            idle = sorted((s for s in sessions.values() if not s.viewers), key=lambda s: s.last_used)
            if not idle:
                raise Busy
            await close_session(idle[0].key)
        assert playwright is not None
        context = await playwright.chromium.launch_persistent_context(
            str(PROFILE_DIR / key),
            headless=True,
            viewport=VIEWPORT,
            user_agent=USER_AGENT,
            locale="pt-BR",
            timezone_id="America/Sao_Paulo",
            args=["--disable-blink-features=AutomationControlled", "--disable-dev-shm-usage"],
        )
        await context.route(is_internal, block_internal)
        session = Session(key, context)
        context.on("page", lambda page: asyncio.create_task(session.opened(page)))
        page = context.pages[0] if context.pages else await context.new_page()
        await session.attach(page)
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


async def reaper() -> None:
    while True:
        await asyncio.sleep(60)
        limit = time.monotonic() - IDLE_SECONDS
        for session in list(sessions.values()):
            if not session.viewers and session.last_used < limit:
                await close_session(session.key)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    global playwright
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    playwright = await async_playwright().start()
    task = asyncio.create_task(reaper())
    try:
        yield
    finally:
        task.cancel()
        for key in list(sessions):
            await close_session(key)
        await playwright.stop()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def require_token(token: str | None) -> None:
    if not token_ok(token):
        raise HTTPException(401, "Token inválido.")


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "sessions": len(sessions), "max": MAX_SESSIONS}


@app.get("/profiles/{key}")
async def profile(key: str, x_browser_token: str | None = Header(None)) -> dict[str, Any]:
    require_token(x_browser_token)
    if not valid_key(key):
        raise HTTPException(404, "Perfil não encontrado.")
    session = sessions.get(key)
    if session is not None:
        cookies = [
            {"domain": cookie.get("domain", ""), "name": cookie.get("name", "")}
            for cookie in await session.context.cookies()
        ]
    else:
        cookies = await asyncio.to_thread(stored_cookies, PROFILE_DIR / key)
    return {"running": session is not None, "cookies": cookies}


@app.delete("/profiles/{key}", status_code=204)
async def delete_profile(key: str, x_browser_token: str | None = Header(None)) -> None:
    require_token(x_browser_token)
    if not valid_key(key):
        raise HTTPException(404, "Perfil não encontrado.")
    async with opening:
        await close_session(key)
        await asyncio.to_thread(shutil.rmtree, PROFILE_DIR / key, True)


@app.post("/control/{key}/navigate")
async def control_navigate(
    key: str, payload: dict, x_browser_token: str | None = Header(None)
) -> dict[str, str]:
    require_token(x_browser_token)
    if not valid_key(key):
        raise HTTPException(404, "Sessão não encontrada.")
    try:
        session = await get_session(key)
        return await session.control_navigate(str(payload.get("url", "")))
    except Busy:
        raise HTTPException(429, "Limite de navegadores abertos.") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except PlaywrightError:
        raise HTTPException(502, "O navegador não conseguiu abrir a página.") from None


@app.post("/control/{key}/read")
async def control_read(key: str, x_browser_token: str | None = Header(None)) -> dict[str, str]:
    require_token(x_browser_token)
    if not valid_key(key):
        raise HTTPException(404, "Sessão não encontrada.")
    try:
        session = await get_session(key)
        return await session.control_read()
    except Busy:
        raise HTTPException(429, "Limite de navegadores abertos.") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except PlaywrightError:
        raise HTTPException(502, "O navegador não conseguiu ler a página.") from None


async def _stream(websocket: WebSocket, key: str) -> None:
    if not token_ok(websocket.headers.get("x-browser-token")):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        session = await get_session(key)
    except Busy:
        await websocket.send_text(json.dumps({
            "type": "error",
            "message": "Limite de navegadores abertos. Feche o navegador de outro bot e tente de novo.",
        }))
        await websocket.close(code=1013)
        return
    except PlaywrightError:
        logger.exception("Falha ao abrir o perfil %s", key)
        await websocket.send_text(json.dumps({"type": "error", "message": "O navegador não abriu."}))
        await websocket.close(code=1011)
        return

    queue: asyncio.Queue[str] = asyncio.Queue(maxsize=4)
    session.viewers.add(queue)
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
        session.viewers.discard(queue)
        session.last_used = time.monotonic()


@app.websocket("/sessions/{bot_id}/stream")
async def stream(websocket: WebSocket, bot_id: UUID) -> None:
    await _stream(websocket, str(bot_id))


@app.websocket("/sessions/user/{user_id}/stream")
async def user_stream(websocket: WebSocket, user_id: UUID) -> None:
    await _stream(websocket, f"user-{user_id}")
