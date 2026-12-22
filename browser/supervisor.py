"""Supervisor de máquinas dos bots: um container Chromium isolado por agente.

Cada bot ganha seu próprio computador (imagem do serviço de navegador, volume
de perfil persistente e token derivado só daquela máquina). O supervisor sobe
sob demanda, para o ocioso depois de MACHINE_IDLE_SECONDS e nunca publica
portas: as máquinas são alcançáveis só pela rede interna do Docker, pelo nome
do container. Acesso só com X-Supervisor-Token (o BROWSER_TOKEN mestre).
"""

import hashlib
import hmac
import http.client
import json
import logging
import os
import secrets
import socket
import threading
import time
from urllib.parse import urlencode

from fastapi import FastAPI, Header, HTTPException

logger = logging.getLogger("supervisor")
DOCKER_SOCK = os.getenv("DOCKER_SOCK", "/var/run/docker.sock")
MAX_MACHINES = int(os.getenv("MACHINES_MAX", "12"))
IDLE_SECONDS = int(os.getenv("MACHINE_IDLE_SECONDS", "300"))
EGRESS_PROXY = os.getenv("MACHINE_EGRESS_PROXY", "http://browser-egress:9001")
MACHINE_PORT = 9000
# Abaixo dos 60 s que a API espera pelo supervisor.
READY_SECONDS = float(os.getenv("MACHINE_READY_SECONDS", "40"))


class UnixConnection(http.client.HTTPConnection):
    def connect(self) -> None:  # type: ignore[override]
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(30)
        self.sock.connect(DOCKER_SOCK)


class DockerClient:
    """API do Docker pelo socket Unix, sem dependência externa."""

    def request(self, method: str, path: str, body: dict | None = None) -> tuple[int, object]:
        conn = UnixConnection("localhost", timeout=30)
        payload = json.dumps(body) if body is not None else None
        headers = {"Content-Type": "application/json"} if payload else {}
        try:
            conn.request(method, path, body=payload, headers=headers)
            response = conn.getresponse()
            raw = response.read()
            status = response.status
        finally:
            conn.close()
        if not raw:
            return status, {}
        try:
            return status, json.loads(raw)
        except ValueError:
            return status, {}


client = DockerClient()
_lock = threading.Lock()
_last_seen: dict[str, float] = {}
_image_cache: str | None = None
_network_cache: str | None = None


def machine_name(bot_id: str) -> str:
    return f"ai-{bot_id.replace('-', '')[:12]}"


def machine_token(bot_id: str) -> str:
    master = os.getenv("BROWSER_TOKEN", "")
    return hmac.new(master.encode(), f"zaizai machine v1\n{bot_id}".encode(),
                    hashlib.sha256).hexdigest()


def _machine_image() -> str:
    global _image_cache
    if _image_cache:
        return _image_cache
    configured = os.getenv("MACHINE_IMAGE", "").strip()
    if configured:
        _image_cache = configured
        return configured
    query = urlencode({"filters": json.dumps(
        {"label": ["com.docker.compose.service=browser"]})})
    status, images = client.request("GET", f"/images/json?{query}")
    if status == 200 and isinstance(images, list) and images:
        first = images[0]
        tags = first.get("RepoTags") or []
        _image_cache = str(first.get("Id") or (tags[0] if tags else ""))
    if not _image_cache:
        raise HTTPException(503, "Imagem do navegador não encontrada para as máquinas.")
    return _image_cache


def _machine_network() -> str:
    global _network_cache
    if _network_cache:
        return _network_cache
    configured = os.getenv("MACHINE_NETWORK", "").strip()
    if configured:
        _network_cache = configured
        return configured
    query = urlencode({"filters": json.dumps(
        {"label": ["com.docker.compose.service=browser"]})})
    status, containers = client.request("GET", f"/containers/json?{query}")
    if status == 200 and isinstance(containers, list) and containers:
        name = str(containers[0]["Id"])
        found, info = client.request("GET", f"/containers/{name}/json")
        if found == 200 and isinstance(info, dict):
            networks = (info.get("NetworkSettings") or {}).get("Networks") or {}
            if networks:
                _network_cache = str(next(iter(networks)))
                return _network_cache
    raise HTTPException(503, "Rede das máquinas não encontrada.")


def _find(bot_id: str) -> dict | None:
    status, info = client.request("GET", f"/containers/{machine_name(bot_id)}/json")
    if status == 404:
        return None
    if status != 200 or not isinstance(info, dict):
        raise HTTPException(502, "Não consegui conversar com o Docker.")
    return info


def _running() -> list[dict]:
    query = urlencode({"filters": json.dumps({"label": ["zaizai.bot"]})})
    status, containers = client.request("GET", f"/containers/json?all=true&{query}")
    if status != 200 or not isinstance(containers, list):
        return []
    return [item for item in containers if item.get("State") == "running"]


def _touch(bot_id: str) -> None:
    with _lock:
        _last_seen[bot_id] = time.monotonic()


def _stop(container_id: str) -> None:
    client.request("POST", f"/containers/{container_id}/stop?t=10")


def _evict_oldest_idle() -> bool:
    running = _running()
    now = time.monotonic()
    with _lock:
        candidates = sorted(running, key=lambda item: _last_seen.get(
            str((item.get("Labels") or {}).get("zaizai.bot", "")), 0.0))
    for candidate in candidates:
        bot = str((candidate.get("Labels") or {}).get("zaizai.bot", ""))
        if now - _last_seen.get(bot, 0.0) < 30:
            continue
        logger.info("máquina ociosa parada por limite bot=%s", bot)
        _stop(str(candidate["Id"]))
        return True
    return False


def _legacy_volume() -> str | None:
    """Volume do serviço único antigo (browser-profiles), para migrar logins na 1ª subida."""
    status, volumes = client.request("GET", "/volumes")
    if status != 200 or not isinstance(volumes, dict):
        return None
    for item in volumes.get("Volumes") or []:
        name = str(item.get("Name") or "")
        if "browser-profiles" in name and not name.startswith("zaizai-profiles-"):
            return name
    return None


def _wait_ready(name: str) -> None:
    """Só devolve a máquina quando o serviço dela responde. O Docker avisa "ligado" segundos antes
    disso, e o primeiro pedido do bot batia numa porta fechada: "navegador indisponível"."""
    deadline = time.monotonic() + READY_SECONDS
    while True:
        conn = http.client.HTTPConnection(name, MACHINE_PORT, timeout=3)
        try:
            conn.request("GET", "/health")
            if conn.getresponse().status == 200:
                return
        except (OSError, http.client.HTTPException):
            pass
        finally:
            conn.close()
        if time.monotonic() > deadline:
            raise HTTPException(504, "A máquina do bot ligou, mas o navegador não respondeu a tempo.")
        time.sleep(0.3)


def _discard(info: dict) -> None:
    """Apaga o contêiner parado. Os logins ficam no volume do bot, que a próxima máquina reaproveita."""
    client.request("DELETE", f"/containers/{info['Id']}?force=true")


def ensure_machine(bot_id: str) -> dict:
    info = _find(bot_id)
    if info is not None and not (info.get("State") or {}).get("Running"):
        # Máquina criada por uma versão anterior: sobe de novo com a imagem atual.
        image, current = str(info.get("Image") or ""), _machine_image()
        if image and current.startswith("sha256:") and image != current:
            logger.info("máquina recriada com a imagem atual bot=%s", bot_id)
            _discard(info)
            info = None
    try:
        return _start_machine(bot_id, info)
    except _StartFailed as exc:
        # Contêiner preso a uma rede ou volume que o deploy trocou: recria uma vez.
        logger.warning("máquina não ligou (%s); recriando bot=%s", exc, bot_id)
        stuck = _find(bot_id)
        if stuck is not None:
            _discard(stuck)
        try:
            return _start_machine(bot_id, None)
        except _StartFailed as again:
            raise HTTPException(502, str(again)) from again


class _StartFailed(Exception):
    pass


def _start_machine(bot_id: str, info: dict | None) -> dict:
    name = machine_name(bot_id)
    if info is None:
        if len(_running()) >= MAX_MACHINES and not _evict_oldest_idle():
            raise HTTPException(503, "Limite de máquinas simultâneas atingido.")
        volume = f"zaizai-profiles-{bot_id}"
        client.request("POST", "/volumes/create", {"Name": volume})
        binds = [f"{volume}:/profiles"]
        env = [
            f"BROWSER_TOKEN={machine_token(bot_id)}",
            "PROFILE_DIR=/profiles",
            f"BROWSER_EGRESS_PROXY={EGRESS_PROXY}",
            "BROWSER_MAX_SESSIONS=4",
            "BROWSER_IDLE_SECONDS=120",
        ]
        legacy = _legacy_volume()
        if legacy:
            binds.append(f"{legacy}:/legacy-profiles:ro")
            env.append("LEGACY_PROFILE_ROOT=/legacy-profiles")
        body = {
            "Image": _machine_image(),
            "Env": env,
            "Labels": {"zaizai.bot": bot_id},
            "HostConfig": {
                "Binds": binds,
                "ShmSize": 268435456,
                "NetworkMode": _machine_network(),
                "RestartPolicy": {"Name": "no"},
            },
        }
        status, created = client.request("POST", f"/containers/create?name={name}", body)
        if status not in (201,) or not isinstance(created, dict) or not created.get("Id"):
            raise HTTPException(502, f"Não consegui criar a máquina do bot (HTTP {status}).")
        info = _find(bot_id)
        if info is None:
            raise HTTPException(502, "Não consegui criar a máquina do bot.")
    state = (info or {}).get("State") or {}
    if not state.get("Running"):
        status, _ = client.request("POST", f"/containers/{info['Id']}/start")  # type: ignore[index]
        if status not in (204, 304):
            raise _StartFailed(f"Não consegui ligar a máquina do bot (HTTP {status}).")
    _touch(bot_id)
    # Também quando já constava ligada: outro pedido pode tê-la ligado agora mesmo.
    _wait_ready(name)
    return {"bot_id": bot_id, "url": f"http://{name}:{MACHINE_PORT}", "running": True}


def machine_status(bot_id: str) -> dict:
    info = _find(bot_id)
    if info is None:
        return {"bot_id": bot_id, "exists": False, "running": False}
    running = bool((info.get("State") or {}).get("Running"))
    return {"bot_id": bot_id, "exists": True, "running": running,
            "url": f"http://{machine_name(bot_id)}:{MACHINE_PORT}" if running else None}


def remove_machine(bot_id: str, *, retire: bool = False) -> None:
    info = _find(bot_id)
    if info is not None:
        _stop(str(info["Id"]))
        client.request("DELETE", f"/containers/{info['Id']}?force=true")
    with _lock:
        _last_seen.pop(bot_id, None)
    if retire:
        client.request("DELETE", f"/volumes/zaizai-profiles-{bot_id}?force=true")


def _reaper(stop: threading.Event) -> None:
    while not stop.wait(60):
        now = time.monotonic()
        with _lock:
            stale = [bot for bot, seen in _last_seen.items() if now - seen > IDLE_SECONDS]
        for bot in stale:
            info = _find(bot)
            if info is not None and (info.get("State") or {}).get("Running"):
                logger.info("máquina ociosa parada bot=%s", bot)
                _stop(str(info["Id"]))


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
_stop_event = threading.Event()


@app.on_event("startup")
def _start_reaper() -> None:
    threading.Thread(target=_reaper, args=(_stop_event,), name="machine-reaper", daemon=True).start()


@app.on_event("shutdown")
def _stop_reaper() -> None:
    _stop_event.set()


def _authorized(token: str | None) -> bool:
    expected = os.getenv("SUPERVISOR_TOKEN", "") or os.getenv("BROWSER_TOKEN", "")
    return bool(expected) and token is not None and secrets.compare_digest(token, expected)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "machines": len(_running()), "max": MAX_MACHINES}


@app.post("/machines/{bot_id}/ensure")
def ensure(bot_id: str, x_supervisor_token: str | None = Header(None)) -> dict:
    if not _authorized(x_supervisor_token):
        raise HTTPException(401, "Token inválido.")
    return ensure_machine(bot_id)


@app.get("/machines/{bot_id}")
def status(bot_id: str, x_supervisor_token: str | None = Header(None)) -> dict:
    if not _authorized(x_supervisor_token):
        raise HTTPException(401, "Token inválido.")
    result = machine_status(bot_id)
    if result["exists"]:
        _touch(bot_id)
    return result


@app.get("/machines")
def listing(x_supervisor_token: str | None = Header(None)) -> list[dict]:
    if not _authorized(x_supervisor_token):
        raise HTTPException(401, "Token inválido.")
    now = time.monotonic()
    out = []
    status_all, containers = client.request(
        "GET", "/containers/json?all=true&" + urlencode(
            {"filters": json.dumps({"label": ["zaizai.bot"]})}))
    if isinstance(containers, list):
        for item in containers:
            bot = str((item.get("Labels") or {}).get("zaizai.bot", ""))
            out.append({"bot_id": bot, "state": item.get("State"),
                        "idle_for": int(now - _last_seen.get(bot, now))})
    return out


@app.delete("/machines/{bot_id}")
def remove(bot_id: str, retire: bool = False,
           x_supervisor_token: str | None = Header(None)) -> dict:
    if not _authorized(x_supervisor_token):
        raise HTTPException(401, "Token inválido.")
    remove_machine(bot_id, retire=retire)
    return {"removed": bot_id, "retired": retire}
