"""Cliente do serviço de navegador isolado: cada bot tem um perfil Chromium próprio."""

import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import logging
import os
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx
from pydantic import BaseModel
from starlette.websockets import WebSocket, WebSocketDisconnect
from websockets.asyncio.client import ClientConnection
from websockets.asyncio.client import connect as ws_connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake

from .attachments import MAX_BYTES
from .db import connect
from .desktop import DesktopOffline, DesktopRpcError, log_activity_for_bot
from .desktop import hub as desktop_hub
from .desktop import machine_for_bot as _desktop_machine_for_bot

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
    # Sem cookie de sessão conferido: abrem para a pessoa entrar, mas não aparecem como conectados.
    App("nuvemshop", "Nuvemshop", "https://www.nuvemshop.com.br/login", "nuvemshop.com.br", frozenset()),
    App("mercadolivre", "Mercado Livre", "https://www.mercadolivre.com.br/", "mercadolivre.com.br", frozenset()),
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


def _supervisor_url() -> str:
    return os.getenv("BROWSER_SUPERVISOR_URL", "").strip().rstrip("/")


def machine_token(bot_id: UUID) -> str:
    """Token isolado da máquina do bot (o supervisor deriva igual)."""
    master = os.getenv("BROWSER_TOKEN", "")
    return hmac.new(master.encode(), f"zaizai machine v1\n{bot_id}".encode(),
                    hashlib.sha256).hexdigest()


_machine_cache: dict[str, tuple[str, float]] = {}
_machine_lock = threading.Lock()
_supervisor_down_until = 0.0


def _machine_headers(bot_id: UUID) -> dict[str, str]:
    return {"X-Browser-Token": machine_token(bot_id)}


# ------------------------------------------------- computador da pessoa (desktop)
#
# Se o dono do bot está com o app desktop conectado, o navegador roda no
# Chrome/Edge dele — a mesma máquina de sempre, só muda o transporte: em vez de
# HTTP no serviço em nuvem, comandos vão por RPC pelo WebSocket do pareamento.

_event_loop: asyncio.AbstractEventLoop | None = None
_desktop_cache: dict[str, tuple[str | None, float]] = {}
_desktop_lock = threading.Lock()


def set_loop(loop: asyncio.AbstractEventLoop) -> None:
    global _event_loop
    _event_loop = loop
    desktop_hub.set_loop(loop)


class _DesktopFailed(Exception):
    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


def _desktop_machine(bot_id: UUID) -> str | None:
    now = time.monotonic()
    with _desktop_lock:
        hit = _desktop_cache.get(str(bot_id))
        if hit and hit[1] > now:
            return hit[0]
    machine = _desktop_machine_for_bot(bot_id)
    with _desktop_lock:
        _desktop_cache[str(bot_id)] = (machine, now + 3)
    return machine


def on_computer(bot_id: UUID) -> bool:
    """O navegador deste bot é o do computador da pessoa, e não o da nuvem."""
    return _desktop_machine(bot_id) is not None


def _rpc(machine_id: str, method_name: str, params: dict, timeout: float = 65) -> object:
    try:
        return desktop_hub.call_sync(machine_id, method_name, params, timeout)
    except DesktopOffline as exc:
        raise BrowserUnavailable(
            "O computador do ZaiZai desconectou no meio. Confira o app desktop.") from exc
    except DesktopRpcError as exc:
        raise _DesktopFailed(str(exc), exc.status) from exc


def _resolve(bot_id: UUID) -> tuple[str, dict[str, str]]:
    """(URL, headers) da máquina do bot — o supervisor sobe sob demanda.

    Sem BROWSER_SUPERVISOR_URL, vale o serviço único de sempre (dev/testes).
    O cache de 10s também é o toque de atividade que mantém a máquina acordada
    enquanto o bot trabalha (o supervisor para o ocioso depois de 5 min).
    """
    global _supervisor_down_until
    supervisor = _supervisor_url()
    if not supervisor:
        return _base_url(), _headers()
    token = os.getenv("BROWSER_TOKEN", "")
    if not token:
        raise BrowserUnavailable("Configure BROWSER_TOKEN para usar o navegador dos bots.")
    now = time.monotonic()
    with _machine_lock:
        hit = _machine_cache.get(str(bot_id))
        if hit and hit[1] > now:
            return hit[0], _machine_headers(bot_id)
        if _supervisor_down_until > now:
            return _base_url(), _headers()
    try:
        with httpx.Client(timeout=60, trust_env=False) as client:
            response = client.post(
                f"{supervisor}/machines/{bot_id}/ensure",
                headers={"X-Supervisor-Token": token})
            response.raise_for_status()
            url = str(response.json()["url"]).rstrip("/")
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        # Supervisor fora do ar não pode travar o bot: cai para o serviço único
        # e não tenta de novo por 30s.
        logger.warning("Supervisor indisponível (%s); usando o navegador único.", exc)
        with _machine_lock:
            _supervisor_down_until = time.monotonic() + 30
        return _base_url(), _headers()
    with _machine_lock:
        _machine_cache[str(bot_id)] = (url, now + 10)
    return url, _machine_headers(bot_id)


def _machine_status(bot_id: UUID) -> dict | None:
    """Estado da máquina sem ligá-la (status de tela não pode acordar PC à toa)."""
    supervisor = _supervisor_url()
    if not supervisor:
        return None
    token = os.getenv("BROWSER_TOKEN", "")
    if not token:
        return None
    try:
        with httpx.Client(timeout=8, trust_env=False) as client:
            response = client.get(
                f"{supervisor}/machines/{bot_id}",
                headers={"X-Supervisor-Token": token})
            response.raise_for_status()
            body = response.json()
        return body if isinstance(body, dict) else None
    except (httpx.HTTPError, ValueError):
        return None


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
    supervisor = _supervisor_url()
    if supervisor:
        token = os.getenv("BROWSER_TOKEN", "")
        try:
            with httpx.Client(timeout=5, trust_env=False) as client:
                response = client.get(
                    f"{supervisor}/health", headers={"X-Supervisor-Token": token})
                response.raise_for_status()
                body = response.json()
            return {"available": True, "sessions": int(body.get("machines", 0)),
                    "max": int(body.get("max", 0))}
        except (httpx.HTTPError, ValueError, TypeError, AttributeError) as exc:
            logger.warning("Supervisor de navegadores indisponível: %s", exc)
        except BrowserUnavailable:
            pass
        # Supervisor fora: sonda o serviço único como reserva antes de desistir.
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
    machine = _desktop_machine(bot_id)
    if machine:
        try:
            body = _rpc(machine, "profile_status", {"bot_id": str(bot_id)}, timeout=10)
        except (BrowserUnavailable, _DesktopFailed):
            return BrowserStatus(available=False, running=False, apps=app_statuses([]))
        body = body if isinstance(body, dict) else {}
        return BrowserStatus(
            available=True,
            running=bool(body.get("running")),
            has_profile=bool(body.get("has_profile") or body.get("running") or body.get("cookies")),
            apps=app_statuses(body.get("cookies", [])),
        )
    if _supervisor_url():
        machine = _machine_status(bot_id)
        if machine is None:
            return BrowserStatus(available=False, running=False, apps=app_statuses([]))
        if not machine.get("running"):
            # Máquina dormindo: não acorda só para mostrar a tela; cookies voltam ao ligar.
            return BrowserStatus(available=True, running=False,
                                 has_profile=bool(machine.get("exists")),
                                 apps=app_statuses([]))
        base, headers = str(machine.get("url") or "").rstrip("/"), _machine_headers(bot_id)
    else:
        base, headers = _base_url(), _headers()
    try:
        with httpx.Client(timeout=8, trust_env=False) as client:
            response = client.get(f"{base}/profiles/{bot_id}", headers=headers)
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
    machine = _desktop_machine(bot_id)
    if machine:
        try:
            _rpc(machine, "delete_profile",
                 {"bot_id": str(bot_id), "retire": retire}, timeout=15)
            return
        except _DesktopFailed as exc:
            raise BrowserUnavailable(
                "Não foi possível encerrar e apagar o navegador do bot.") from exc
    supervisor = _supervisor_url()
    try:
        with httpx.Client(timeout=15, trust_env=False) as client:
            if supervisor:
                client.delete(
                    f"{supervisor}/machines/{bot_id}",
                    headers={"X-Supervisor-Token": os.getenv("BROWSER_TOKEN", "")},
                    params={"retire": "true"} if retire else None,
                ).raise_for_status()
                with _machine_lock:
                    _machine_cache.pop(str(bot_id), None)
            else:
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


async def _wait_for_desktop_route(bot_id: UUID) -> None:
    while True:
        await asyncio.sleep(2)
        if await asyncio.to_thread(stream_machine, bot_id):
            return


async def proxy(
    websocket: WebSocket,
    bot_id: UUID,
    start_url: str | None,
    authorized: Callable[[], Awaitable[bool]],
) -> None:
    """Liga o WebSocket do usuário à transmissão do perfil do bot."""
    try:
        base, headers = _resolve(bot_id)
    except BrowserUnavailable as exc:
        await websocket.close(code=1011, reason=str(exc)[:120])
        return
    url = base.replace("http", "ws", 1) + f"/sessions/{bot_id}/stream"
    try:
        async with ws_connect(
            url, additional_headers=headers, max_size=8 * 1024 * 1024, open_timeout=30
        ) as upstream:
            if start_url:
                await upstream.send(json.dumps({"type": "navigate", "url": start_url}))
            guard = asyncio.create_task(_wait_for_revocation(authorized))
            route_guard = asyncio.create_task(_wait_for_desktop_route(bot_id))
            tasks = [
                guard,
                route_guard,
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
            if route_guard in done:
                await _close(websocket, 1012, "O destino do navegador mudou. Reconectando.")
                return
    except (OSError, InvalidHandshake, TimeoutError) as exc:
        logger.warning("Serviço de navegador indisponível: %s", exc)
        await _close(websocket, 1011, "O navegador dos bots está indisponível.")
        return
    await _close(websocket, 1000, "")


async def proxy_desktop(
    websocket: WebSocket,
    bot_id: UUID,
    machine_id: str,
    start_url: str | None,
    authorized: Callable[[], Awaitable[bool]],
) -> None:
    """Liga o painel à tela do Chrome/Edge no computador da pessoa (mesmo protocolo)."""
    set_loop(asyncio.get_running_loop())
    key = str(bot_id)
    queue = desktop_hub.subscribe(key)
    route_changed = False

    def unavailable() -> bool:
        return (desktop_hub.capabilities(machine_id).get("paused", False)
                or not desktop_hub.connected(machine_id))
    try:
        await desktop_hub.notify(machine_id, {"kind": "watch", "bot_id": key, "on": True})
        if start_url:
            await desktop_hub.notify(machine_id, {
                "kind": "event", "bot_id": key,
                "event": {"type": "navigate", "url": start_url}})
    except DesktopOffline:
        desktop_hub.unsubscribe(key, queue)
        await _close(websocket, 1011, "O computador do ZaiZai está desligado.")
        return

    async def client_to_machine() -> None:
        nonlocal route_changed
        while True:
            message = await websocket.receive_text()
            if unavailable():
                route_changed = True
                return
            if len(message) > 16_384:
                continue
            try:
                event = json.loads(message)
            except json.JSONDecodeError:
                continue
            if isinstance(event, dict):
                await desktop_hub.notify(machine_id, {
                    "kind": "event", "bot_id": key, "event": event})

    async def machine_to_client() -> None:
        nonlocal route_changed
        while True:
            message = await queue.get()
            if unavailable():
                route_changed = True
                return
            await websocket.send_text(message)

    async def watch_route() -> None:
        nonlocal route_changed
        # Pausou (ou o PC caiu) com o painel aberto: fecha este stream para o
        # painel reconectar — na próxima vez a rota já resolve pro destino novo.
        while True:
            await asyncio.sleep(2)
            if (unavailable()
                    or await asyncio.to_thread(stream_machine, bot_id) != machine_id):
                route_changed = True
                return

    guard = asyncio.create_task(_wait_for_revocation(authorized))
    tasks = [
        guard,
        asyncio.create_task(client_to_machine()),
        asyncio.create_task(machine_to_client()),
        asyncio.create_task(watch_route()),
    ]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            error = task.exception()
            if error and not isinstance(error, (WebSocketDisconnect, ConnectionClosed)):
                logger.error("Falha na transmissão do computador", exc_info=error)
        if guard in done:
            await _close(websocket, 1008, "Sessão inválida.")
            return
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        desktop_hub.unsubscribe(key, queue)
        if desktop_hub.watcher_count(key) == 0:
            with contextlib.suppress(DesktopOffline, RuntimeError):
                await desktop_hub.notify(machine_id, {"kind": "watch", "bot_id": key, "on": False})
    await _close(
        websocket, 1012 if route_changed else 1000,
        "O destino do navegador mudou. Reconectando." if route_changed else "")


async def _close(websocket: WebSocket, code: int, reason: str) -> None:
    try:
        await websocket.close(code=code, reason=reason)
    except RuntimeError:
        pass


class AgentBusy(BrowserUnavailable):
    pass


_AGENT_ROUTES = {
    ("POST", ""): "agent_start",
    ("GET", ""): "agent_status",
    ("POST", "/control"): "agent_control",
    ("GET", "/snapshot"): "agent_snapshot",
    ("POST", "/act"): "agent_act",
    ("DELETE", ""): "agent_finish",
}


# Destino original de cada corrida; "" representa nuvem e None, sem corrida.
# Nenhuma mudança de permissão pode transferir uma corrida já iniciada.
_desktop_agent_machines: dict[str, tuple[str, float, str]] = {}


def _remember_desktop_agent(bot_id: UUID, machine_id: str) -> None:
    token = str(uuid4())
    if os.getenv("DATABASE_URL"):
        with connect() as conn, conn.transaction():
            conn.execute(
                """INSERT INTO browser_run_routes (bot_id, machine_id, route_token)
                   VALUES (%s, %s, %s) ON CONFLICT (bot_id) DO UPDATE
                   SET machine_id = EXCLUDED.machine_id, route_token = EXCLUDED.route_token,
                       started_at = clock_timestamp()""",
                (bot_id, UUID(machine_id) if machine_id else None, UUID(token)))
    with _desktop_lock:
        _desktop_agent_machines[str(bot_id)] = (machine_id, time.monotonic(), token)


def _forget_desktop_agent(bot_id: UUID) -> None:
    with _desktop_lock:
        hit = _desktop_agent_machines.pop(str(bot_id), None)
    if hit and os.getenv("DATABASE_URL"):
        with connect() as conn, conn.transaction():
            conn.execute(
                "DELETE FROM browser_run_routes WHERE bot_id = %s AND route_token = %s",
                (bot_id, UUID(hit[2])))


def _desktop_lifecycle_machine(bot_id: UUID) -> str | None:
    if os.getenv("DATABASE_URL"):
        with connect() as conn:
            row = conn.execute(
                """SELECT machine_id, route_token FROM browser_run_routes WHERE bot_id = %s
                   AND started_at > clock_timestamp() - interval '2 hours'""", (bot_id,),
            ).fetchone()
        if row is None:
            with _desktop_lock:
                _desktop_agent_machines.pop(str(bot_id), None)
            return None
        machine_id = str(row["machine_id"]) if row["machine_id"] else ""
        with _desktop_lock:
            _desktop_agent_machines[str(bot_id)] = (
                machine_id, time.monotonic(), str(row["route_token"]))
        return machine_id
    with _desktop_lock:
        hit = _desktop_agent_machines.get(str(bot_id))
        if hit is None:
            return None
        machine_id, started, _token = hit
        if time.monotonic() - started > 2 * 3600:
            _desktop_agent_machines.pop(str(bot_id), None)
            return None
        return machine_id


def stream_machine(bot_id: UUID) -> str | None:
    """Painel e takeover usam a mesma corrida, inclusive em outro processo."""
    original = _desktop_lifecycle_machine(bot_id)
    if original is not None:
        if not original:
            return None
        # Pausa/revogação interrompe o stream local; não mantém captura aberta.
        return original if _desktop_machine_for_bot(bot_id) == original else None
    return _desktop_machine_for_bot(bot_id)


def _agent_machine(bot_id: UUID, *, lifecycle: bool = False) -> str | None:
    original = _desktop_lifecycle_machine(bot_id)
    current = _desktop_machine(bot_id)
    if original is None:
        return current
    if original and not lifecycle and current != original:
        raise BrowserUnavailable("O acesso ao computador desta execução foi interrompido.")
    return original


def _agent(method: str, bot_id: UUID, path: str = "", body: dict | None = None) -> dict:
    """Chamada ao modo agente do serviço. 404 = o agente já foi encerrado."""
    rpc_method = _AGENT_ROUTES.get((method, path))
    machine = (_desktop_machine(bot_id) if rpc_method == "agent_start" else _agent_machine(
        bot_id, lifecycle=rpc_method in {"agent_status", "agent_control", "agent_finish"}))
    if machine:
        if rpc_method is None:
            raise BrowserUnavailable("O computador não suporta essa ação do navegador.")
        try:
            payload = _rpc(machine, rpc_method,
                           {"bot_id": str(bot_id), **(body or {})}, timeout=65)
        except _DesktopFailed as exc:
            if exc.status == 409:
                raise AgentBusy(
                    "Já estou usando o navegador agora. Espere eu terminar ou clique em Parar."
                ) from exc
            if exc.status == 429:
                raise BrowserUnavailable(
                    "Limite de navegadores abertos. Feche o navegador de outro bot e tente de novo."
                ) from exc
            if exc.status == 404:
                if rpc_method == "agent_finish":
                    _forget_desktop_agent(bot_id)
                return {"gone": True}
            raise BrowserUnavailable("O navegador não conseguiu concluir essa ação.") from exc
        if rpc_method == "agent_start":
            _remember_desktop_agent(bot_id, machine)
            log_activity_for_bot(
                bot_id, "browse_start",
                str((body or {}).get("url") or (body or {}).get("goal") or "")[:160],
                "navegação iniciada", machine)
        elif rpc_method == "agent_finish":
            _forget_desktop_agent(bot_id)
            log_activity_for_bot(
                bot_id, "browse_finish", "", "navegação encerrada", machine)
        return payload if isinstance(payload, dict) else {}
    base, headers = _resolve(bot_id)
    try:
        with httpx.Client(timeout=60, trust_env=False) as client:
            response = client.request(
                method,
                f"{base}/sessions/{bot_id}/agent{path}",
                headers=headers,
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
    if rpc_method == "agent_start" and 200 <= response.status_code < 300:
        _remember_desktop_agent(bot_id, "")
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
    machine = _agent_machine(bot_id, lifecycle=True)
    if machine:
        with contextlib.suppress(BrowserUnavailable, _DesktopFailed):
            _rpc(machine, "agent_control",
                 {"bot_id": str(bot_id), "command": "stop", "run_id": run_id}, timeout=3)
        return
    try:
        if _supervisor_url():
            # Parar não acorda máquina dormindo: sem máquina ligada, nada a sinalizar.
            machine = _machine_status(bot_id)
            if not machine or not machine.get("running"):
                return
            base, headers = str(machine["url"]).rstrip("/"), _machine_headers(bot_id)
        else:
            base, headers = _base_url(), _headers()
        with httpx.Client(timeout=2, trust_env=False) as client:
            client.post(f"{base}/sessions/{bot_id}/agent/control", headers=headers,
                        json={"command": "stop", "run_id": run_id})
    except (httpx.HTTPError, BrowserUnavailable):
        logger.debug("O worker ainda pode encerrar a execução %s pelo banco.", run_id)


def agent_snapshot(bot_id: UUID) -> dict:
    return _agent("GET", bot_id, "/snapshot")


def agent_screenshot(bot_id: UUID) -> bytes:
    machine = _agent_machine(bot_id)
    if machine:
        try:
            payload = _rpc(machine, "agent_screenshot", {"bot_id": str(bot_id)}, timeout=18)
        except _DesktopFailed as exc:
            if exc.status == 413:
                raise BrowserUnavailable("A página é grande demais para capturar inteira.") from exc
            raise BrowserUnavailable("Não consegui capturar a página inteira.") from exc
        encoded = payload.get("png") if isinstance(payload, dict) else None
        data = base64.b64decode(encoded or "")
        if len(data) > MAX_BYTES:
            raise BrowserUnavailable("A captura da página inteira excedeu 10 MB.")
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise BrowserUnavailable("O navegador devolveu uma captura inválida.")
        return data
    base, headers = _resolve(bot_id)
    try:
        with httpx.Client(timeout=18, trust_env=False) as client:
            with client.stream("GET", f"{base}/sessions/{bot_id}/agent/screenshot",
                               headers=headers) as response:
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
    machine = _desktop_machine(bot_id)
    if machine:
        try:
            payload = _rpc(machine, "snapshot", {"bot_id": str(bot_id)}, timeout=30)
        except _DesktopFailed as exc:
            if exc.status == 404:
                return {"gone": True}
            raise BrowserUnavailable("Não consegui ler a página aberta.") from exc
        return payload if isinstance(payload, dict) else {}
    base, headers = _resolve(bot_id)
    try:
        with httpx.Client(timeout=30, trust_env=False) as client:
            response = client.get(f"{base}/sessions/{bot_id}/snapshot", headers=headers)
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
    finally:
        _forget_desktop_agent(bot_id)


def check(bot_id: UUID, target: str = "whatsapp") -> dict:
    """Liga o navegador do bot, vê se um app (whatsapp, gmail...) ou site tem novidade e desliga.

    status: ok (com unread e, se houver, chats), needs_login, busy (alguém usando o navegador
    ou limite de navegadores abertos), timeout ou error.
    """
    machine = _desktop_machine(bot_id)
    if machine:
        params: dict = {"bot_id": str(bot_id)}
        if target.startswith("https://"):
            params["url"] = target
        else:
            params["app"] = target
        try:
            payload = _rpc(machine, "check", params, timeout=95)
        except _DesktopFailed as exc:
            if exc.status in (409, 429):
                return {"status": "busy"}
            if exc.status == 410:
                return {"status": "gone"}
            raise BrowserUnavailable("O navegador não conseguiu conferir o app.") from exc
        return payload if isinstance(payload, dict) else {"status": "error"}
    base, headers = _resolve(bot_id)
    try:
        with httpx.Client(timeout=90, trust_env=False) as client:
            response = client.post(
                f"{base}/sessions/{bot_id}/check", headers=headers,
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
