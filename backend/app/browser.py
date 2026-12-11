"""Cliente do serviço de navegador isolado: cada bot tem um perfil Chromium próprio."""

import asyncio
import json
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx
from pydantic import BaseModel
from starlette.websockets import WebSocket, WebSocketDisconnect
from websockets.asyncio.client import ClientConnection
from websockets.asyncio.client import connect as ws_connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class App:
    id: str
    name: str
    url: str
    domain: str
    session_cookies: frozenset[str]


# Um app conta como conectado quando o perfil do bot tem o cookie de sessão do login.
APPS = (
    App(
        "instagram",
        "Instagram",
        "https://www.instagram.com/accounts/login/",
        "instagram.com",
        frozenset({"sessionid"}),
    ),
    App(
        "linkedin",
        "LinkedIn",
        "https://www.linkedin.com/login",
        "linkedin.com",
        frozenset({"li_at"}),
    ),
    App("x", "X", "https://x.com/i/flow/login", "x.com", frozenset({"auth_token"})),
    App(
        "facebook",
        "Facebook",
        "https://www.facebook.com/login",
        "facebook.com",
        frozenset({"c_user"}),
    ),
    App("tiktok", "TikTok", "https://www.tiktok.com/login", "tiktok.com", frozenset({"sessionid"})),
    App(
        "google",
        "Google",
        "https://accounts.google.com/",
        "google.com",
        frozenset({"SID", "__Secure-1PSID"}),
    ),
    App(
        "gmail",
        "Gmail",
        "https://mail.google.com/",
        "google.com",
        frozenset({"SID", "__Secure-1PSID"}),
    ),
    App(
        "outlook",
        "Outlook",
        "https://outlook.live.com/mail/",
        "live.com",
        frozenset({"WLSSC"}),
    ),
)


class AppStatus(BaseModel):
    id: str
    name: str
    url: str
    connected: bool


class BrowserStatus(BaseModel):
    available: bool
    running: bool
    apps: list[AppStatus]


class BrowserUnavailable(Exception):
    pass


def _base_url() -> str:
    return os.getenv("BROWSER_URL", "http://browser:9000").rstrip("/")


def _headers() -> dict[str, str]:
    token = os.getenv("BROWSER_TOKEN", "")
    if not token:
        raise BrowserUnavailable("Configure BROWSER_TOKEN para usar o navegador dos bots.")
    return {"X-Browser-Token": token}


def _matches(domain: str, app: App) -> bool:
    host = domain.lstrip(".").lower()
    return host == app.domain or host.endswith("." + app.domain)


def app_statuses(cookies: list[dict[str, str]]) -> list[AppStatus]:
    return [
        AppStatus(
            id=app.id,
            name=app.name,
            url=app.url,
            connected=any(
                cookie.get("name") in app.session_cookies
                and _matches(cookie.get("domain", ""), app)
                for cookie in cookies
            ),
        )
        for app in APPS
    ]


def capacity() -> dict[str, int | bool]:
    """Sessões de navegador abertas agora e o máximo que o serviço aceita."""
    try:
        with httpx.Client(timeout=5, trust_env=False) as client:
            response = client.get(f"{_base_url()}/health", headers=_headers())
            response.raise_for_status()
            body = response.json()
        return {
            "available": True,
            "sessions": int(body.get("sessions", 0)),
            "max": int(body.get("max", 0)),
        }
    except (httpx.HTTPError, ValueError, TypeError, AttributeError) as exc:
        logger.warning("Serviço de navegador indisponível: %s", exc)
    except BrowserUnavailable:
        pass
    return {"available": False, "sessions": 0, "max": 0}


def status(key: str) -> BrowserStatus:
    try:
        with httpx.Client(timeout=8, trust_env=False) as client:
            response = client.get(f"{_base_url()}/profiles/{key}", headers=_headers())
            response.raise_for_status()
            body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Serviço de navegador indisponível: %s", exc)
        return BrowserStatus(available=False, running=False, apps=app_statuses([]))
    except BrowserUnavailable:
        return BrowserStatus(available=False, running=False, apps=app_statuses([]))
    return BrowserStatus(
        available=True,
        running=bool(body.get("running")),
        apps=app_statuses(body.get("cookies", [])),
    )


def reset(key: str) -> None:
    try:
        with httpx.Client(timeout=15, trust_env=False) as client:
            client.delete(f"{_base_url()}/profiles/{key}", headers=_headers()).raise_for_status()
    except httpx.HTTPError as exc:
        raise BrowserUnavailable("O navegador dos bots está indisponível. Tente de novo.") from exc


def _control(key: str, action: str, body: dict | None = None) -> dict:
    """Chamada de controle do bot sobre o próprio navegador."""
    try:
        with httpx.Client(timeout=45, trust_env=False) as client:
            response = client.post(
                f"{_base_url()}/control/{key}/{action}", headers=_headers(), json=body or {}
            )
            response.raise_for_status()
            return response.json()
    except httpx.HTTPStatusError as exc:
        detail = ""
        try:
            detail = exc.response.json().get("detail", "")
        except ValueError:
            pass
        raise BrowserUnavailable(detail or "O navegador não concluiu a ação.") from exc
    except httpx.HTTPError as exc:
        raise BrowserUnavailable("O navegador dos bots está indisponível. Tente de novo.") from exc


def navigate(key: str, url: str) -> dict:
    return _control(key, "navigate", {"url": url})


def read_page(key: str) -> dict:
    return _control(key, "read")


async def _client_to_upstream(websocket: WebSocket, upstream: ClientConnection) -> None:
    while True:
        message = await websocket.receive_text()
        if len(message) > 16_384:
            continue
        await upstream.send(message)


async def _upstream_to_client(websocket: WebSocket, upstream: ClientConnection) -> None:
    async for message in upstream:
        await websocket.send_text(message if isinstance(message, str) else message.decode())


async def _wait_for_revocation(authorized: Callable[[], Awaitable[bool]]) -> None:
    while True:
        await asyncio.sleep(5)
        if not await authorized():
            return


async def proxy(
    websocket: WebSocket,
    key: str,
    start_url: str | None,
    authorized: Callable[[], Awaitable[bool]],
) -> None:
    """Liga o WebSocket do usuário à transmissão do perfil do bot."""
    try:
        headers = _headers()
    except BrowserUnavailable as exc:
        await websocket.close(code=1011, reason=str(exc)[:120])
        return
    path = f"/sessions/user/{key[5:]}/stream" if key.startswith("user-") else f"/sessions/{key}/stream"
    url = _base_url().replace("http", "ws", 1) + path
    try:
        async with ws_connect(
            url, additional_headers=headers, max_size=8 * 1024 * 1024, open_timeout=30
        ) as upstream:
            if start_url:
                await upstream.send(json.dumps({"type": "navigate", "url": start_url}))
            guard = asyncio.create_task(_wait_for_revocation(authorized))
            tasks = [
                guard,
                asyncio.create_task(_client_to_upstream(websocket, upstream)),
                asyncio.create_task(_upstream_to_client(websocket, upstream)),
            ]
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    error = task.exception()
                    if error and not isinstance(error, (WebSocketDisconnect, ConnectionClosed)):
                        logger.error("Falha na transmissão do navegador", exc_info=error)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            if guard in done:
                await _close(websocket, 1008, "Sessão inválida.")
                return
    except (OSError, InvalidHandshake, TimeoutError) as exc:
        logger.warning("Serviço de navegador indisponível: %s", exc)
        await _close(websocket, 1011, "O navegador dos bots está indisponível.")
        return
    await _close(websocket, 1000, "")


async def _close(websocket: WebSocket, code: int, reason: str) -> None:
    try:
        await websocket.close(code=code, reason=reason)
    except RuntimeError:
        pass
