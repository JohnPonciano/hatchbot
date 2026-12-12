"""Cliente do serviço de navegador isolado: cada bot tem um perfil Chromium próprio."""

import asyncio
import json
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from pydantic import BaseModel
from starlette.websockets import WebSocket, WebSocketDisconnect
from websockets.asyncio.client import ClientConnection
from websockets.asyncio.client import connect as ws_connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake

from .attachments import MAX_BYTES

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
    # O login do WhatsApp Web fica no IndexedDB, não em cookie: o app abre, mas não aparece
    # como conectado.
    App("whatsapp", "WhatsApp", "https://web.whatsapp.com/", "whatsapp.com", frozenset()),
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
)


class AppStatus(BaseModel):
    id: str
    name: str
    url: str
    connected: bool


class BrowserStatus(BaseModel):
    available: bool
    running: bool
    has_profile: bool = False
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


def status(bot_id: UUID) -> BrowserStatus:
    try:
        with httpx.Client(timeout=8, trust_env=False) as client:
            response = client.get(f"{_base_url()}/profiles/{bot_id}", headers=_headers())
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
        has_profile=bool(body.get("has_profile") or body.get("running") or body.get("cookies")),
        apps=app_statuses(body.get("cookies", [])),
    )


def reset(bot_id: UUID, *, retire: bool = False) -> None:
    try:
        with httpx.Client(timeout=15, trust_env=False) as client:
            client.delete(
                f"{_base_url()}/profiles/{bot_id}",
                headers=_headers(),
                params={"retire": "true"} if retire else None,
            ).raise_for_status()
    except httpx.HTTPError as exc:
        raise BrowserUnavailable("O navegador dos bots está indisponível. Tente de novo.") from exc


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
    bot_id: UUID,
    start_url: str | None,
    authorized: Callable[[], Awaitable[bool]],
) -> None:
    """Liga o WebSocket do usuário à transmissão do perfil do bot."""
    try:
        headers = _headers()
    except BrowserUnavailable as exc:
        await websocket.close(code=1011, reason=str(exc)[:120])
        return
    url = _base_url().replace("http", "ws", 1) + f"/sessions/{bot_id}/stream"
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


class AgentBusy(BrowserUnavailable):
    pass


def _agent(method: str, bot_id: UUID, path: str = "", body: dict | None = None) -> dict:
    """Chamada ao modo agente do serviço. 404 = o agente já foi encerrado."""
    try:
        with httpx.Client(timeout=60, trust_env=False) as client:
            response = client.request(
                method,
                f"{_base_url()}/sessions/{bot_id}/agent{path}",
                headers=_headers(),
                json=body,
            )
    except httpx.HTTPError as exc:
        raise BrowserUnavailable("O navegador dos bots está indisponível.") from exc
    if response.status_code == 409:
        raise AgentBusy("Já estou usando o navegador agora. Espere eu terminar ou clique em Parar.")
    if response.status_code == 429:
        raise BrowserUnavailable(
            "Limite de navegadores abertos. Feche o navegador de outro bot e tente de novo."
        )
    if response.status_code == 404:
        return {"gone": True}
    if response.status_code == 204:
        return {}
    try:
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise BrowserUnavailable("O navegador não conseguiu concluir essa ação.") from exc
    return payload if isinstance(payload, dict) else {}


def agent_start(bot_id: UUID, name: str, goal: str, run_id: int | None = None) -> None:
    _agent("POST", bot_id, body={"name": name, "goal": goal, "run_id": run_id})


def agent_state(bot_id: UUID) -> dict:
    return _agent("GET", bot_id)


def agent_control(bot_id: UUID, command: str) -> dict:
    return _agent("POST", bot_id, "/control", {"command": command})


def stop_run(bot_id: UUID, run_id: int) -> None:
    """Sinaliza só a execução cancelada. A fila já registra o cancelamento no banco."""
    try:
        with httpx.Client(timeout=2, trust_env=False) as client:
            client.post(f"{_base_url()}/sessions/{bot_id}/agent/control", headers=_headers(),
                        json={"command": "stop", "run_id": run_id})
    except (httpx.HTTPError, BrowserUnavailable):
        logger.debug("O worker ainda pode encerrar a execução %s pelo banco.", run_id)


def agent_snapshot(bot_id: UUID) -> dict:
    return _agent("GET", bot_id, "/snapshot")


def agent_screenshot(bot_id: UUID) -> bytes:
    try:
        with httpx.Client(timeout=18, trust_env=False) as client:
            with client.stream("GET", f"{_base_url()}/sessions/{bot_id}/agent/screenshot",
                               headers=_headers()) as response:
                if response.status_code == 413:
                    raise BrowserUnavailable("A página é grande demais para capturar inteira.")
                response.raise_for_status()
                if response.headers.get("Content-Type") != "image/png":
                    raise BrowserUnavailable("O navegador não devolveu uma imagem PNG.")
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_BYTES:
                        raise BrowserUnavailable("A captura da página inteira excedeu 10 MB.")
    except httpx.HTTPError as exc:
        raise BrowserUnavailable("Não consegui capturar a página inteira.") from exc
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise BrowserUnavailable("O navegador devolveu uma captura inválida.")
    return bytes(data)


def agent_act(bot_id: UUID, step: dict, label: str) -> dict:
    return _agent("POST", bot_id, "/act", {**step, "label": label})


# Apps de mensagem em que o bot nunca envia: escreve e deixa a pessoa conferir e enviar.
SEND_LOCKED_HOSTS = (
    "whatsapp.com",
    "instagram.com",
    "messenger.com",
    "facebook.com",
    "telegram.org",
)


def send_locked(url: str) -> bool:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    return any(host == domain or host.endswith("." + domain) for domain in SEND_LOCKED_HOSTS)


def page_snapshot(bot_id: UUID) -> dict:
    """Texto da aba aberta, sem precisar do modo agente. {"gone": True} se o navegador fechou."""
    try:
        with httpx.Client(timeout=30, trust_env=False) as client:
            response = client.get(f"{_base_url()}/sessions/{bot_id}/snapshot", headers=_headers())
    except httpx.HTTPError as exc:
        raise BrowserUnavailable("O navegador dos bots está indisponível.") from exc
    if response.status_code == 404:
        return {"gone": True}
    try:
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise BrowserUnavailable("Não consegui ler a página aberta.") from exc
    return payload if isinstance(payload, dict) else {}


def agent_finish(bot_id: UUID) -> None:
    try:
        _agent("DELETE", bot_id)
    except BrowserUnavailable:
        logger.warning("Não consegui encerrar o modo agente do bot %s", bot_id)


def check(bot_id: UUID, target: str = "whatsapp") -> dict:
    """Liga o navegador do bot, vê se um app (whatsapp, gmail...) ou site tem novidade e desliga.

    status: ok (com unread e, se houver, chats), needs_login, busy (alguém usando o navegador
    ou limite de navegadores abertos), timeout ou error.
    """
    try:
        with httpx.Client(timeout=90, trust_env=False) as client:
            response = client.post(
                f"{_base_url()}/sessions/{bot_id}/check", headers=_headers(),
                json={"url": target} if target.startswith("https://") else {"app": target},
            )
    except httpx.HTTPError as exc:
        raise BrowserUnavailable("O navegador dos bots está indisponível.") from exc
    if response.status_code in (409, 429):
        return {"status": "busy"}
    if response.status_code == 410:
        return {"status": "gone"}
    try:
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise BrowserUnavailable("O navegador não conseguiu conferir o app.") from exc
    return payload if isinstance(payload, dict) else {"status": "error"}
