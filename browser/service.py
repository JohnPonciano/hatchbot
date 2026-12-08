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

    def broadcast(self, message: str) -> None:
        for queue in list(self.viewers):
            if queue.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            queue.put_nowait(message)

    def state(self) -> str:
        pages = [page for page in self.context.pages if not page.is_closed()]
        return json.dumps({
            "type": "state",
            "url": self.page.url if self.page and not self.page.is_closed() else "",
            "tabs": len(pages),
        })

    async def attach(self, page: Page) -> None:
        async with self.switching:
            if self.cdp is not None:
                with contextlib.suppress(PlaywrightError):
                    await self.cdp.detach()
            self.page = page
            cdp = await self.context.new_cdp_session(page)
            self.cdp = cdp
            cdp.on("Page.screencastFrame", lambda params: asyncio.create_task(self._frame(cdp, params)))
            page.on("close", lambda _: asyncio.create_task(self._fallback(page)))
            page.on("framenavigated", lambda frame: frame == page.main_frame and self.broadcast(self.state()))
            await cdp.send("Page.startScreencast", {
                "format": "jpeg", "quality": 62,
                "maxWidth": VIEWPORT["width"], "maxHeight": VIEWPORT["height"],
            })
            self.broadcast(self.state())

    async def _frame(self, cdp: CDPSession, params: dict[str, Any]) -> None:
        with contextlib.suppress(PlaywrightError):
            await cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})
        if cdp is not self.cdp:
            return
        self.last_frame = json.dumps({"type": "frame", "data": params["data"]})
        self.broadcast(self.last_frame)

    async def _fallback(self, closed: Page) -> None:
        if self.page is not closed:
            return
        with contextlib.suppress(PlaywrightError):
            pages = [page for page in self.context.pages if not page.is_closed()]
            await self.attach(pages[-1] if pages else await self.context.new_page())

    async def handle(self, event: dict[str, Any]) -> None:
        self.last_used = time.monotonic()
        page = self.page
        if page is None or page.is_closed():
            return
        kind = event.get("type")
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
        context.on("page", lambda page: asyncio.create_task(session.attach(page)))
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
        cookies = await asyncio.to_thread(stored_cookies, PROFILE_DIR / str(bot_id))
    return {"running": session is not None, "cookies": cookies}


@app.delete("/profiles/{bot_id}", status_code=204)
async def delete_profile(bot_id: UUID, x_browser_token: str | None = Header(None)) -> None:
    require_token(x_browser_token)
    key = str(bot_id)
    async with opening:
        await close_session(key)
        await asyncio.to_thread(shutil.rmtree, PROFILE_DIR / key, True)


@app.websocket("/sessions/{bot_id}/stream")
async def stream(websocket: WebSocket, bot_id: UUID) -> None:
    if not token_ok(websocket.headers.get("x-browser-token")):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        session = await get_session(str(bot_id))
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
    session.viewers.add(queue)
    queue.put_nowait(session.state())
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
