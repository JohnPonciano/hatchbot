"""Computadores pareados com o app desktop: o bot dirige o Chrome/Edge da pessoa.

O app conecta num WebSocket só (token de pareamento) e executa o mesmo protocolo
do serviço de navegador em nuvem: comandos RPC (snapshot, act, screenshot...) e a
transmissão da tela (state/frame) para o painel. Este módulo guarda o pareamento
e faz a ponte — quem decide a rota é `browser.py` (máquina online tem prioridade).
"""

import asyncio
import contextlib
import json
import logging
import secrets
import time
from typing import Any
from uuid import UUID

from starlette.websockets import WebSocket, WebSocketDisconnect

from .auth import token_hash
from .db import Connection, connect

logger = logging.getLogger(__name__)


class DesktopLimit(Exception):
    pass


class DesktopOffline(Exception):
    pass


class DesktopRpcError(Exception):
    def __init__(self, message: str, status: int = 502) -> None:
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------ pareamento


def create_machine(conn: Connection, user: Any, name: str, platform: str, app_version: str) -> dict:
    """Registra um computador e devolve o token uma única vez (só o hash fica no banco)."""
    from .enterprise import company_limits

    limit = company_limits(conn, user.company_id)["machines"]
    count = conn.execute(
        "SELECT count(*) AS n FROM desktop_machines WHERE company_id = %s", (user.company_id,)
    ).fetchone()["n"]
    if count >= limit:
        raise DesktopLimit(
            f"O plano comporta {limit} computador(es) pareado(s). Revogue um deles ou peça "
            "máquinas extras ao administrador.")
    token = secrets.token_urlsafe(32)
    with conn.transaction():
        row = conn.execute(
            """INSERT INTO desktop_machines (company_id, user_id, name, platform, app_version, token_hash)
               VALUES (%s, %s, %s, %s, %s, %s)
               RETURNING id, name, platform, app_version, last_seen_at, created_at""",
            (user.company_id, user.id, name.strip()[:80] or "Meu computador",
             platform.strip()[:24], app_version.strip()[:24], token_hash(token)),
        ).fetchone()
    return {**dict(row), "token": token}


def list_machines(conn: Connection, user: Any) -> list[dict]:
    rows = conn.execute(
        """SELECT id, name, platform, app_version, last_seen_at, created_at
           FROM desktop_machines WHERE user_id = %s ORDER BY last_seen_at DESC""",
        (user.id,),
    ).fetchall()
    return [{**dict(row), "online": hub.connected(str(row["id"]))} for row in rows]


def revoke_machine(conn: Connection, user: Any, machine_id: UUID) -> bool:
    with conn.transaction():
        deleted = conn.execute(
            "DELETE FROM desktop_machines WHERE id = %s AND user_id = %s RETURNING id",
            (machine_id, user.id),
        ).fetchone()
    if deleted:
        hub.close_soon(str(machine_id))
    return deleted is not None


def machine_by_token(conn: Connection, token: str | None) -> dict | None:
    if not token:
        return None
    row = conn.execute(
        "SELECT id, company_id, user_id, name FROM desktop_machines WHERE token_hash = %s",
        (token_hash(token),),
    ).fetchone()
    return dict(row) if row else None


def touch_machine(machine_id: str) -> None:
    now = time.monotonic()
    if now - _touched.get(machine_id, 0.0) < 60:
        return
    _touched[machine_id] = now
    try:
        with connect() as conn, conn.transaction():
            conn.execute(
                "UPDATE desktop_machines SET last_seen_at = clock_timestamp() WHERE id = %s",
                (machine_id,))
    except Exception:  # noqa: BLE001 - heartbeat nunca derruba a conexão
        logger.debug("Heartbeat do computador %s falhou.", machine_id, exc_info=True)


_touched: dict[str, float] = {}


def machine_for_token(token: str | None) -> dict | None:
    try:
        with connect() as conn:
            return machine_by_token(conn, token)
    except Exception:  # noqa: BLE001
        logger.debug("Pareamento do computador falhou na busca.", exc_info=True)
        return None


def machine_for_bot(bot_id: UUID) -> str | None:
    """Computador conectado do dono do bot (o mais recente), ou None."""
    try:
        with connect() as conn:
            row = conn.execute("SELECT user_id FROM bots WHERE id = %s", (bot_id,)).fetchone()
            if row is None:
                return None
            rows = conn.execute(
                """SELECT id FROM desktop_machines WHERE user_id = %s
                   ORDER BY last_seen_at DESC""", (row["user_id"],)).fetchall()
    except Exception:  # noqa: BLE001 - banco fora não pode parecer "tem computador"
        logger.debug("Busca de computador do bot %s falhou.", bot_id, exc_info=True)
        return None
    for candidate in rows:
        if hub.connected(str(candidate["id"])):
            return str(candidate["id"])
    return None


# ------------------------------------------------------------------------ hub


class Hub:
    """Pontes vivas: computador <-> comandos do backend e tela do painel."""

    def __init__(self) -> None:
        self._connections: dict[str, WebSocket] = {}
        self._pending: dict[str, tuple[str, asyncio.Future]] = {}
        self._watchers: dict[str, set[asyncio.Queue[str]]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def connected(self, machine_id: str) -> bool:
        return machine_id in self._connections

    def online_count(self) -> int:
        return len(self._connections)

    def close_soon(self, machine_id: str) -> None:
        ws = self._connections.get(machine_id)
        if ws is None or self._loop is None:
            return
        asyncio.run_coroutine_threadsafe(self._close(ws), self._loop)

    @staticmethod
    async def _close(ws: WebSocket) -> None:
        with contextlib.suppress(Exception):
            await ws.close(code=1008, reason="Computador revogado.")

    async def register(self, machine_id: str, ws: WebSocket) -> None:
        self.set_loop(asyncio.get_running_loop())
        old = self._connections.get(machine_id)
        self._connections[machine_id] = ws
        if old is not None and old is not ws:
            await self._close(old)

    async def unregister(self, machine_id: str, ws: WebSocket) -> None:
        if self._connections.get(machine_id) is ws:
            self._connections.pop(machine_id, None)
        for request_id, (owner, future) in list(self._pending.items()):
            if owner == machine_id and not future.done():
                future.set_exception(DesktopOffline("O computador desconectou."))
                self._pending.pop(request_id, None)

    async def call(
        self, machine_id: str, method: str, params: dict[str, Any], timeout: float = 65,
    ) -> Any:
        ws = self._connections.get(machine_id)
        if ws is None:
            raise DesktopOffline("O computador não está conectado.")
        request_id = secrets.token_urlsafe(12)
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[request_id] = (machine_id, future)
        try:
            await ws.send_text(json.dumps(
                {"kind": "rpc", "id": request_id, "method": method, "params": params}))
            return await asyncio.wait_for(future, timeout)
        except TimeoutError as exc:
            raise DesktopOffline("O computador demorou para responder.") from exc
        finally:
            self._pending.pop(request_id, None)

    async def notify(self, machine_id: str, payload: dict[str, Any]) -> None:
        ws = self._connections.get(machine_id)
        if ws is None:
            raise DesktopOffline("O computador não está conectado.")
        await ws.send_text(json.dumps(payload))

    def subscribe(self, bot_id: str) -> asyncio.Queue[str]:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=4)
        self._watchers.setdefault(bot_id, set()).add(queue)
        return queue

    def watcher_count(self, bot_id: str) -> int:
        return len(self._watchers.get(bot_id, ()))

    def unsubscribe(self, bot_id: str, queue: asyncio.Queue[str]) -> None:
        watchers = self._watchers.get(bot_id)
        if watchers:
            watchers.discard(queue)
            if not watchers:
                self._watchers.pop(bot_id, None)

    def publish(self, bot_id: str, message: str) -> None:
        for queue in list(self._watchers.get(bot_id, ())):
            if queue.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            queue.put_nowait(message)

    async def handle(self, websocket: WebSocket, machine_id: str) -> None:
        """Loop da conexão do computador: resultados de RPC, tela e heartbeat."""
        await self.register(machine_id, websocket)
        try:
            await websocket.send_text(json.dumps(
                {"kind": "hello", "machine_id": machine_id}))
        except Exception:  # noqa: BLE001
            await self.unregister(machine_id, websocket)
            return
        try:
            while True:
                raw = await websocket.receive_text()
                try:
                    packet = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if not isinstance(packet, dict):
                    continue
                kind = packet.get("kind")
                if kind == "rpc_result":
                    pending = self._pending.pop(str(packet.get("id", "")), None)
                    if pending is None:
                        continue
                    future = pending[1]
                    if future.done():
                        continue
                    if packet.get("ok"):
                        future.set_result(packet.get("result"))
                    else:
                        error = packet.get("error") or {}
                        future.set_exception(DesktopRpcError(
                            str(error.get("message") or "O computador falhou na ação."),
                            int(error.get("status") or 502)))
                elif kind == "publish":
                    message = packet.get("message")
                    if isinstance(message, dict):
                        self.publish(str(packet.get("bot_id", "")), json.dumps(message))
                elif kind == "ping":
                    asyncio.create_task(asyncio.to_thread(touch_machine, machine_id))
                    with contextlib.suppress(Exception):
                        await websocket.send_text(json.dumps({"kind": "pong"}))
        except WebSocketDisconnect:
            pass
        finally:
            await self.unregister(machine_id, websocket)


hub = Hub()
