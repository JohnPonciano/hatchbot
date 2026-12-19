"""Computadores pareados com o app desktop: o bot dirige o Chrome/Edge da pessoa.

O app conecta num WebSocket só (token de pareamento) e executa o mesmo protocolo
do serviço de navegador em nuvem: comandos RPC (snapshot, act, screenshot...) e a
transmissão da tela (state/frame) para o painel. Este módulo guarda o pareamento
e faz a ponte — quem decide a rota é `browser.py` (máquina online tem prioridade).
"""

import asyncio
import contextlib
import ipaddress
import json
import logging
import os
import secrets
import time
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from starlette.websockets import WebSocket, WebSocketDisconnect

from .auth import token_hash
from .db import Connection, connect

logger = logging.getLogger(__name__)

# Pseudo-servidor das ferramentas do computador da pessoa no fluxo de tools do
# chat (mesmo caminho das ferramentas Google): leitura roda direto; escrita,
# terminal e abrir programas passam pelo cartão de aprovação.
SERVER = "Computador"

WRITE_TOOLS = frozenset({"fs_write", "shell_exec", "clipboard_write", "app_open"})

_TOOL_DEFS: dict[str, dict[str, Any]] = {
    "computer_info": {
        "description": "Resumo do computador pareado: pastas liberadas e permissões ativas.",
        "read_only": True, "input_schema": {"type": "object", "properties": {}},
    },
    "fs_list": {
        "description": "Lista os arquivos de uma pasta liberada do computador da pessoa "
                       "(sem path, lista a primeira pasta liberada).",
        "read_only": True,
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}},
    },
    "fs_read": {
        "description": "Lê um arquivo de texto de uma pasta liberada do computador da pessoa.",
        "read_only": True,
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
    },
    "fs_write": {
        "description": "Escreve um arquivo de texto numa pasta liberada do computador da pessoa.",
        "read_only": False,
        "input_schema": {"type": "object",
                         "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                         "required": ["path", "content"]},
    },
    "fs_search": {
        "description": "Procura arquivo por nome (e, com content=true, por texto dentro) nas pastas liberadas.",
        "read_only": True,
        "input_schema": {"type": "object",
                         "properties": {"query": {"type": "string"}, "path": {"type": "string"},
                                        "content": {"type": "boolean"}},
                         "required": ["query"]},
    },
    "shell_exec": {
        "description": "Roda um comando no terminal do computador da pessoa sobre uma pasta liberada "
                       "(só aparece quando ela permitiu nas configurações do app).",
        "read_only": False,
        "input_schema": {"type": "object",
                         "properties": {"command": {"type": "string"}, "cwd": {"type": "string"}},
                         "required": ["command"]},
    },
    "clipboard_read": {
        "description": "Lê o texto atual da área de transferência do computador da pessoa "
                       "(só quando ela permitiu nas configurações do app).",
        "read_only": True, "input_schema": {"type": "object", "properties": {}},
    },
    "clipboard_write": {
        "description": "Coloca um texto na área de transferência do computador da pessoa.",
        "read_only": False,
        "input_schema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
    },
    "app_open": {
        "description": "Abre um programa, arquivo ou URL no computador da pessoa.",
        "read_only": False,
        "input_schema": {"type": "object", "properties": {"target": {"type": "string"}}, "required": ["target"]},
    },
}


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
        """SELECT m.id, m.name, m.platform, m.app_version, m.last_seen_at, m.created_at,
                  EXISTS (SELECT 1 FROM sessions s
                          WHERE s.desktop_machine_id = m.id
                            AND s.expires_at > clock_timestamp()) AS web_session
           FROM desktop_machines m WHERE m.user_id = %s ORDER BY m.last_seen_at DESC""",
        (user.id,),
    ).fetchall()
    return [{**dict(row), "online": hub.connected(str(row["id"]))} for row in rows]


def _delete_machine_tree(conn: Connection, machine_id: UUID, user_id: UUID | None) -> bool:
    """Apaga o computador e, antes dele sumir, as sessões web que ele abriu.

    A linha da máquina é travada (FOR UPDATE) antes de apagar as sessões: a
    troca de código de sessão também trava essa linha antes de inserir, então
    nenhuma sessão nova escapa entre o DELETE das sessões e o da máquina
    (senão o ON DELETE SET NULL a deixaria órfã e autenticada).
    """
    with conn.transaction():
        exists = conn.execute(
            """SELECT 1 FROM desktop_machines
               WHERE id = %s AND (%s::uuid IS NULL OR user_id = %s) FOR UPDATE""",
            (machine_id, user_id, user_id),
        ).fetchone()
        if exists is None:
            return False
        conn.execute("DELETE FROM sessions WHERE desktop_machine_id = %s", (machine_id,))
        conn.execute("DELETE FROM desktop_machines WHERE id = %s", (machine_id,))
    hub.close_soon(str(machine_id))
    return True


def revoke_machine(conn: Connection, user: Any, machine_id: UUID) -> bool:
    return _delete_machine_tree(conn, machine_id, user.id)


def revoke_machine_by_token(conn: Connection, token: str | None) -> bool:
    """'Sair da conta' do app: o próprio token do computador encerra o pareamento."""
    machine = machine_by_token(conn, token)
    if machine is None:
        return False
    return _delete_machine_tree(conn, UUID(str(machine["id"])), None)


# ------------------------------------------------------- sessão web do app (SSO)
#
# Um clique em Entrar e a janela está logada: o app pede um código único (60 s)
# com o token dele, carrega /api/desktop/session?code=… e recebe o mesmo cookie
# do login comum. A sessão guarda o computador para aparecer na lista e ser
# revogada junto com o pareamento.

SESSION_CODE_TTL_SECONDS = 60


def create_session_code(conn: Connection, machine: dict) -> str:
    code = secrets.token_urlsafe(32)
    with conn.transaction():
        # Mesma trava da revogação: sem máquina, nada de código novo.
        locked = conn.execute(
            "SELECT 1 FROM desktop_machines WHERE id = %s FOR UPDATE", (machine["id"],),
        ).fetchone()
        if locked is None:
            raise DeviceError("Computador não pareado.", 401)
        conn.execute(
            "DELETE FROM desktop_session_codes WHERE expires_at <= clock_timestamp()")
        conn.execute(
            """INSERT INTO desktop_session_codes
               (code_hash, machine_id, user_id, company_id, expires_at)
               VALUES (%s, %s, %s, %s, clock_timestamp() + %s * interval '1 second')""",
            (token_hash(code), machine["id"], machine["user_id"], machine["company_id"],
             SESSION_CODE_TTL_SECONDS),
        )
    return code


def exchange_session_code(conn: Connection, code: str) -> dict:
    code_hash = token_hash(code or "")
    with conn.transaction():
        row = conn.execute(
            """UPDATE desktop_session_codes SET used_at = clock_timestamp()
               WHERE code_hash = %s AND used_at IS NULL
                 AND expires_at > clock_timestamp()
               RETURNING machine_id, user_id, company_id""",
            (code_hash,),
        ).fetchone()
        if row is not None:
            machine = conn.execute(
                "SELECT name FROM desktop_machines WHERE id = %s", (row["machine_id"],)
            ).fetchone()
            return {**dict(row), "machine_name": machine["name"] if machine else ""}
        existing = conn.execute(
            "SELECT 1 FROM desktop_session_codes WHERE code_hash = %s", (code_hash,)
        ).fetchone()
    if existing is None:
        raise DeviceError("Código de login inválido.", 404)
    raise DeviceError("Este código já foi usado ou expirou. Feche e tente de novo pelo aplicativo.", 410)


# ------------------------------------------------- login por código (dispositivo)
#
# O app pede um código, abre o navegador para a pessoa logar e autorizar, e
# troca o código pelo token de pareamento. O user_code é curto e digitável;
# o device_code (segredo, hasheado) é o que o app guarda para a troca.

DEVICE_CODE_TTL_SECONDS = 600
_USER_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_starts: dict[str, list[float]] = {}


class DeviceError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _format_user_code(stripped: str) -> str:
    return f"{stripped[:4]}-{stripped[4:]}" if len(stripped) == 8 else stripped


def _normalize_user_code(value: str) -> str:
    cleaned = "".join(ch for ch in (value or "").upper() if ch.isalnum())
    return cleaned


def start_allowed(ip: str) -> bool:
    """Teto simples de inícios por IP (a tabela é limpa de expirados a cada pedido)."""
    now = time.monotonic()
    recent = [stamp for stamp in _starts.get(ip, []) if now - stamp < 3600]
    _starts[ip] = recent
    if len(recent) >= 10:
        return False
    recent.append(now)
    return True


def start_device(conn: Connection, name: str, platform: str, app_version: str) -> dict:
    user_code = "".join(secrets.choice(_USER_CODE_ALPHABET) for _ in range(8))
    device_code = secrets.token_urlsafe(32)
    with conn.transaction():
        conn.execute(
            "DELETE FROM desktop_device_codes WHERE expires_at <= clock_timestamp()")
        conn.execute(
            """INSERT INTO desktop_device_codes
               (device_code_hash, user_code, name, platform, app_version, expires_at)
               VALUES (%s, %s, %s, %s, %s, clock_timestamp() + %s * interval '1 second')""",
            (token_hash(device_code), user_code, name.strip()[:80], platform.strip()[:24],
             app_version.strip()[:24], DEVICE_CODE_TTL_SECONDS),
        )
    return {"device_code": device_code, "user_code": _format_user_code(user_code)}


def _device_row(conn: Connection, column: str, value: str) -> dict | None:
    row = conn.execute(
        f"""SELECT id, user_code, name, platform, status, machine_token, machine_id,
                   expires_at <= clock_timestamp() AS expired, expires_at
            FROM desktop_device_codes WHERE {column} = %s""", (value,),
    ).fetchone()
    return dict(row) if row else None


def device_info(conn: Connection, user_code: str) -> dict:
    row = _device_row(conn, "user_code", _normalize_user_code(user_code))
    if row is None:
        raise DeviceError("Código não encontrado. Confira e tente de novo.", 404)
    if row["expired"] or row["status"] != "pending":
        raise DeviceError("Este código expirou. Gere outro no aplicativo ZaiZai.", 410)
    return {"name": row["name"], "platform": row["platform"], "expires_at": row["expires_at"]}


def authorize_device(conn: Connection, user: Any, user_code: str) -> dict:
    """A pessoa (logada) autoriza: cria a máquina e guarda o token para a troca."""
    row = _device_row(conn, "user_code", _normalize_user_code(user_code))
    if row is None:
        raise DeviceError("Código não encontrado. Confira e tente de novo.", 404)
    if row["expired"] or row["status"] != "pending":
        raise DeviceError("Este código expirou. Gere outro no aplicativo ZaiZai.", 410)
    machine = create_machine(conn, user, row["name"] or "Meu computador",
                             row["platform"], "")
    with conn.transaction():
        conn.execute(
            """UPDATE desktop_device_codes
               SET status = 'authorized', company_id = %s, user_id = %s,
                   machine_id = %s, machine_token = %s
               WHERE id = %s""",
            (user.company_id, user.id, machine["id"], machine["token"], row["id"]))
    return {"machine_id": str(machine["id"]), "name": machine["name"]}


def exchange_device(conn: Connection, device_code: str) -> dict:
    """A troca do app: pendente -> pending; autorizado -> token uma única vez."""
    row = _device_row(conn, "device_code_hash", token_hash(device_code or ""))
    if row is None:
        raise DeviceError("Sessão de login não encontrada. Comece de novo no aplicativo.", 404)
    if row["expired"]:
        with conn.transaction():
            conn.execute("DELETE FROM desktop_device_codes WHERE id = %s", (row["id"],))
        raise DeviceError("O código expirou antes da autorização. Comece de novo no aplicativo.", 410)
    if row["status"] != "authorized":
        return {"status": "pending"}
    with conn.transaction():
        conn.execute("DELETE FROM desktop_device_codes WHERE id = %s", (row["id"],))
    return {"status": "authorized", "token": row["machine_token"],
            "machine_id": str(row["machine_id"]) if row["machine_id"] else None}


# ------------------------------------------------- release pública e versão mínima

RELEASES_PAGE = "https://github.com/JohnPonciano/zaizai-desktop/releases"
_RELEASE_CACHE: dict[str, Any] = {}
_RELEASE_CACHE_AT = float("-inf")  # a primeira leitura sempre busca
_RELEASE_TTL_SECONDS = 600


def _github_latest_payload() -> dict | None:
    try:
        with httpx.Client(
            timeout=8, trust_env=False,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "zaizai-server"},
        ) as client:
            response = client.get(
                "https://api.github.com/repos/JohnPonciano/zaizai-desktop/releases/latest")
            if response.status_code != 200:
                return None
            data = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    assets = data.get("assets") or []

    def pick(suffixes: tuple[str, ...]) -> str | None:
        for asset in assets:
            if str(asset.get("name", "")).lower().endswith(suffixes):
                return asset.get("browser_download_url")
        return None

    return {
        "version": str(data.get("tag_name") or "").lstrip("v") or None,
        "windows_url": pick((".exe",)),
        "linux_url": pick((".appimage", ".deb")),
        "page_url": data.get("html_url"),
    }


def latest_release() -> dict:
    """Versão e links da release mais recente do app (cache de 10 min).

    DESKTOP_DOWNLOAD_URL (.exe) tem prioridade para o Windows — permite
    espelhar o instalador sem depender do GitHub em produção.
    """
    global _RELEASE_CACHE_AT
    fresh = None
    if time.monotonic() - _RELEASE_CACHE_AT >= _RELEASE_TTL_SECONDS:
        fresh = _github_latest_payload()
        # Marca a tentativa mesmo se falhou: sem isso, cada abertura da página
        # pagaria outra espera de até 8 s durante uma queda do GitHub.
        _RELEASE_CACHE_AT = time.monotonic()
        if fresh is not None:
            _RELEASE_CACHE.update(fresh)
    data = _RELEASE_CACHE
    override = os.getenv("DESKTOP_DOWNLOAD_URL", "").strip()
    windows = override if override.lower().endswith(".exe") else (
        data.get("windows_url") or f"{RELEASES_PAGE}/latest")
    return {
        "version": data.get("version"),
        "windows_url": windows,
        "linux_url": data.get("linux_url") or f"{RELEASES_PAGE}/latest",
        "page_url": data.get("page_url") or RELEASES_PAGE,
    }


def _parse_version(value: str) -> tuple[list[int], list[str]]:
    """Semver de verdade: build metadata (+...) não afeta a ordem e
    pré-release (-...) ordena abaixo da release correspondente."""
    core = str(value or "").strip().lstrip("v").split("+", 1)[0]
    numbers, _, prerelease = core.partition("-")
    parts: list[int] = []
    for chunk in numbers.split("."):
        digits = ""
        for ch in chunk:
            if ch.isdigit():
                digits += ch
            else:
                break
        parts.append(int(digits) if digits else 0)
    return (parts + [0, 0, 0])[:3], prerelease.split(".") if prerelease else []


def version_at_least(current: str, minimum: str) -> bool:
    cur_nums, cur_pre = _parse_version(current)
    min_nums, min_pre = _parse_version(minimum)
    if cur_nums != min_nums:
        return cur_nums > min_nums
    if not cur_pre and not min_pre:
        return True
    if not cur_pre:
        return True  # estável >= pré-release do mesmo núcleo
    if not min_pre:
        return False  # pré-release < estável do mesmo núcleo
    for left, right in zip(cur_pre, min_pre):
        if left == right:
            continue
        left_num, right_num = left.isdigit(), right.isdigit()
        if left_num and right_num:
            return int(left) > int(right)
        if left_num:
            return False  # numérico < alfanumérico (semver)
        if right_num:
            return True
        return left > right
    return len(cur_pre) >= len(min_pre)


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


def bot_computer_enabled(conn: Connection, bot_id: UUID) -> bool:
    row = conn.execute(
        "SELECT computer_enabled FROM bots WHERE id = %s", (bot_id,)).fetchone()
    return bool(row and row["computer_enabled"])


def machine_status(machine_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Estado vivo na API, inclusive para workers sem acesso ao hub."""
    if hub._loop is not None:
        return {
            machine_id: hub.capabilities(machine_id)
            for machine_id in machine_ids
            if hub.connected(machine_id) and not hub.capabilities(machine_id).get("paused")
        }
    token = os.getenv("BROWSER_TOKEN", "")
    if not machine_ids or not token:
        return {}
    base_url = os.getenv("DESKTOP_API_URL", "http://api:8000").rstrip("/")
    try:
        with httpx.Client(timeout=6, trust_env=False) as client:
            response = client.post(
                f"{base_url}/api/internal/desktop/status",
                headers={"X-Dot-Request": "1", "X-Browser-Token": token},
                json={"machine_ids": machine_ids},
            )
            response.raise_for_status()
            return response.json()["machines"]
    except (httpx.HTTPError, ValueError, KeyError):
        logger.debug("Consulta do estado do desktop pela ponte falhou.", exc_info=True)
        return {}


def machine_for_bot(bot_id: UUID) -> str | None:
    """Computador conectado do dono do bot (o mais recente), ou None.

    Bot com o uso do computador desligado nas configurações nem aparece aqui:
    o navegador dele volta para a nuvem mesmo com o app conectado.
    """
    try:
        with connect() as conn:
            row = conn.execute(
                "SELECT user_id, computer_enabled FROM bots WHERE id = %s", (bot_id,)).fetchone()
            if row is None or not row["computer_enabled"]:
                return None
            rows = conn.execute(
                """SELECT id FROM desktop_machines WHERE user_id = %s
                   ORDER BY last_seen_at DESC""", (row["user_id"],)).fetchall()
    except Exception:  # noqa: BLE001 - banco fora não pode parecer "tem computador"
        logger.debug("Busca de computador do bot %s falhou.", bot_id, exc_info=True)
        return None
    machine_ids = [str(candidate["id"]) for candidate in rows]
    online = machine_status(machine_ids)
    return next((machine_id for machine_id in machine_ids if machine_id in online), None)


def machine_for_owner(user_id: UUID) -> str | None:
    """Computador conectado da pessoa (o mais recentemente visto), ou None."""
    try:
        with connect() as conn:
            rows = conn.execute(
                """SELECT id FROM desktop_machines WHERE user_id = %s
                   ORDER BY last_seen_at DESC""", (user_id,)).fetchall()
    except Exception:  # noqa: BLE001
        logger.debug("Busca de computador do usuário %s falhou.", user_id, exc_info=True)
        return None
    machine_ids = [str(candidate["id"]) for candidate in rows]
    online = machine_status(machine_ids)
    return next((machine_id for machine_id in machine_ids if machine_id in online), None)


def latest_machine_id(user_id: UUID) -> str | None:
    """Máquina mais recente da pessoa (só banco) — para processos fora da API.

    O hub mora na API; o worker não enxerga as conexões vivas, então usa o
    last_seen_at recente como aproximação de "online" para avisos.
    """
    try:
        with connect() as conn:
            row = conn.execute(
                """SELECT id FROM desktop_machines
                   WHERE user_id = %s AND last_seen_at > clock_timestamp() - interval '2 minutes'
                   ORDER BY last_seen_at DESC LIMIT 1""", (user_id,),
            ).fetchone()
    except Exception:  # noqa: BLE001
        logger.debug("Busca de máquina recente do usuário %s falhou.", user_id, exc_info=True)
        return None
    return str(row["id"]) if row else None


def notify_owner_sync(user_id: UUID, payload: dict[str, Any]) -> bool:
    """Avisa o app desktop da pessoa (melhor esforço; nunca derruba o fluxo)."""
    machine_id = latest_machine_id(user_id)
    if machine_id is None:
        return False
    packet = {"kind": "notify", **payload}
    if hub._loop is not None and hub.connected(machine_id):
        try:
            asyncio.run_coroutine_threadsafe(
                hub.notify(machine_id, packet), hub._loop).result(timeout=5)
            return True
        except Exception:  # noqa: BLE001
            return False
    base_url = os.getenv("DESKTOP_API_URL", "http://api:8000").rstrip("/")
    try:
        with httpx.Client(timeout=6, trust_env=False) as client:
            response = client.post(
                f"{base_url}/api/internal/desktop/notify",
                headers={"X-Dot-Request": "1", "X-Browser-Token": os.getenv("BROWSER_TOKEN", "")},
                json={"machine_id": machine_id, "payload": packet},
            )
            return bool(response.status_code == 200 and response.json().get("delivered"))
    except Exception:  # noqa: BLE001
        return False


def specs_for_owner(user_id: UUID, bot_id: UUID | None = None) -> list:
    """Ferramentas do computador como o bot as vê — só as que a máquina anunciou.

    Sem app conectado, nenhuma: o bot nem fica sabendo que elas existem.
    Bot com computer_enabled desligado também não vê nenhuma.
    """
    from .providers import ToolSpec

    if bot_id is not None:
        try:
            with connect() as conn:
                if not bot_computer_enabled(conn, bot_id):
                    return []
        except Exception:  # noqa: BLE001
            logger.debug("Permissão de computador do bot %s falhou.", bot_id, exc_info=True)
            return []
    machine_id = machine_for_owner(user_id)
    if machine_id is None:
        return []
    caps = machine_status([machine_id]).get(machine_id)
    if caps is None:
        return []
    has_workspaces = int(caps.get("workspaceCount") or 0) > 0
    allowed = {"computer_info", "app_open", "clipboard_write"}
    if has_workspaces:
        allowed |= {"fs_list", "fs_read", "fs_write", "fs_search"}
    if caps.get("shell"):
        allowed.add("shell_exec")
    if caps.get("clipboardRead"):
        allowed.add("clipboard_read")
    return [
        ToolSpec(server=SERVER, name=name, description=spec["description"],
                 input_schema=spec["input_schema"], read_only=spec["read_only"])
        for name, spec in _TOOL_DEFS.items() if name in allowed
    ]


def format_result(tool: str, result: Any) -> str:
    """O resultado do computador vira o texto que o bot lê de volta."""
    if isinstance(result, str):
        return result[:6000] or "A ferramenta rodou sem saída."
    if isinstance(result, dict):
        if tool == "fs_read" and isinstance(result.get("text"), str):
            return result["text"][:6000]
        if tool == "shell_exec":
            parts = [f"exit={result.get('exitCode')}"]
            if result.get("stdout"):
                parts.append(f"stdout:\n{result['stdout']}")
            if result.get("stderr"):
                parts.append(f"stderr:\n{result['stderr']}")
            if result.get("timedOut"):
                parts.append("(comando encerrado por tempo limite)")
            return "\n".join(parts)[:6000]
    try:
        return json.dumps(result, ensure_ascii=False)[:6000] or "A ferramenta rodou sem saída."
    except (TypeError, ValueError):
        return "A ferramenta rodou, mas o resultado não pôde ser lido."


def run_tool_sync(machine_id: str, tool: str, arguments: dict[str, Any], timeout: float = 130) -> str:
    """Executa uma ferramenta do computador a partir de qualquer processo.

    O hub mora na API (o WebSocket é dela); o worker chama a API por HTTP
    interno quando não está no mesmo processo. Levanta DesktopOffline /
    DesktopRpcError — quem chama traduz para ToolResult/cartão.
    """
    result = hub.call_sync(machine_id, tool, arguments, timeout)
    return format_result(tool, result)


# --------------------------------------------------------- registro de atividade
#
# O que os bots fizeram no PC da pessoa, visível para ela por 30 dias: data,
# bot, ferramenta, alvo (pasta/URL/comando) e resumo curto do resultado —
# nunca o conteúdo lido de arquivos ou páginas.

ACTIVITY_DAYS = 30


def activity_target(arguments: dict[str, Any]) -> str:
    for key in ("path", "command", "target", "url", "query"):
        value = arguments.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:160]
    return ""


def log_activity(
    conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID | None,
    machine_id: str | None, tool: str, target: str, summary: str,
) -> None:
    with conn.transaction():
        conn.execute(
            """INSERT INTO computer_activity
               (company_id, user_id, bot_id, machine_id, tool, target, result_summary)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (company_id, user_id, bot_id,
             UUID(machine_id) if machine_id else None,
             tool[:60], target[:200], summary[:200]),
        )
        conn.execute(
            f"DELETE FROM computer_activity WHERE created_at < clock_timestamp() - interval '{ACTIVITY_DAYS} days'")


def log_activity_for_bot(
    bot_id: UUID, tool: str, target: str, summary: str, machine_id: str | None = None,
) -> None:
    """Registra uso do computador por um bot; falha aqui nunca derruba o fluxo."""
    try:
        with connect() as conn:
            row = conn.execute(
                "SELECT company_id, user_id FROM bots WHERE id = %s", (bot_id,)).fetchone()
            if row is None:
                return
            log_activity(conn, row["company_id"], row["user_id"], bot_id,
                         machine_id or machine_for_owner(row["user_id"]),
                         tool, target, summary)
    except Exception:  # noqa: BLE001
        logger.debug("Registro de atividade do bot %s falhou.", bot_id, exc_info=True)


# ------------------------------------------------------------ sistemas do bot
#
# Sistemas que a pessoa já usa (intranet, sistema da oficina): o endereço fica
# aqui, o login fica só no perfil do navegador no PC dela. O bot vê a lista no
# contexto e navega pelo app desktop — a nuvem continua sem IPs privados.


def is_local_url(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    if not host or host == "localhost" or host.endswith((".local", ".internal")):
        return host != ""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_private or address.is_loopback or address.is_link_local


def list_systems(conn: Connection, bot_id: UUID) -> list[dict]:
    rows = conn.execute(
        """SELECT id, name, url, last_login_at, created_at FROM bot_systems
           WHERE bot_id = %s ORDER BY created_at, id""", (bot_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def create_system(conn: Connection, user: Any, bot_id: UUID, name: str, url: str) -> dict:
    parsed = urlsplit(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username:
        raise DeviceError("Informe um endereço válido (http:// ou https://), sem usuário na URL.", 422)
    with conn.transaction():
        row = conn.execute(
            """INSERT INTO bot_systems (bot_id, company_id, user_id, name, url)
               VALUES (%s, %s, %s, %s, %s)
               RETURNING id, name, url, last_login_at, created_at""",
            (bot_id, user.company_id, user.id, name.strip()[:80], url.strip()[:2048]),
        ).fetchone()
    return dict(row)


def delete_system(conn: Connection, user: Any, bot_id: UUID, system_id: UUID) -> bool:
    with conn.transaction():
        deleted = conn.execute(
            """DELETE FROM bot_systems
               WHERE id = %s AND bot_id = %s AND company_id = %s AND user_id = %s
               RETURNING id""",
            (system_id, bot_id, user.company_id, user.id),
        ).fetchone()
    return deleted is not None


def mark_system_login(conn: Connection, system_id: UUID) -> None:
    with conn.transaction():
        conn.execute(
            "UPDATE bot_systems SET last_login_at = clock_timestamp() WHERE id = %s",
            (system_id,))


def owner_desktop_online(user_id: UUID) -> bool:
    """Consulta conexão e pausa reais, nunca apenas o último heartbeat."""
    return machine_for_owner(user_id) is not None


def augment_instructions(conn: Connection, bot_id: UUID, user_id: UUID, instructions: str) -> str:
    """Acrescenta ao briefing a lista curta de sistemas do bot (nome, URL, login)."""
    # Transação própria: chamado do worker fora de bloco, um SELECT solto
    # abriria transação implícita e o resto do job viraria savepoint.
    with conn.transaction():
        rows = list_systems(conn, bot_id)
    if not rows:
        return instructions
    lines = [
        "Sistemas da pessoa (use o navegador deste bot; o login foi feito pela pessoa "
        "no computador dela e o ZaiZai nunca vê nem guarda a senha):",
    ]
    has_local = False
    for row in rows:
        has_local = has_local or is_local_url(str(row["url"]))
        logged = row["last_login_at"]
        state = (f"logado em {logged.strftime('%d/%m/%Y %H:%M')}" if logged
                 else "ainda não logado — peça para a pessoa usar Entrar agora nas configurações deste bot")
        lines.append(f"- {row['name']} — {row['url']} ({state})")
    lines.append(
        "Prefira estes sistemas quando o pedido for sobre eles. Ler e procurar roda "
        "direto; enviar, salvar, excluir, comprar ou mandar mensagem pedem aprovação.")
    if has_local and not owner_desktop_online(user_id):
        lines.append(
            "O app desktop está desconectado agora: para acessar um sistema da rede "
            "local, diga que você precisa do ZaiZai aberto no computador da pessoa.")
    return f"{instructions}\n\n" + "\n".join(lines)


def activity_for_user(conn: Connection, user: Any, limit: int = 50) -> list[dict]:
    rows = conn.execute(
        f"""SELECT a.id, a.tool, a.target, a.result_summary, a.created_at, b.name AS bot_name
           FROM computer_activity a LEFT JOIN bots b ON b.id = a.bot_id
           WHERE a.user_id = %s
             AND a.created_at > clock_timestamp() - interval '{ACTIVITY_DAYS} days'
           ORDER BY a.id DESC LIMIT %s""",
        (user.id, limit),
    ).fetchall()
    return [dict(row) for row in rows]


# ------------------------------------------------------------------------ hub


class Hub:
    """Pontes vivas: computador <-> comandos do backend e tela do painel."""

    def __init__(self) -> None:
        self._connections: dict[str, WebSocket] = {}
        self._pending: dict[str, tuple[str, asyncio.Future]] = {}
        self._watchers: dict[str, set[asyncio.Queue[str]]] = {}
        self._capabilities: dict[str, dict[str, Any]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def connected(self, machine_id: str) -> bool:
        return machine_id in self._connections

    def capabilities(self, machine_id: str) -> dict[str, Any]:
        return self._capabilities.get(machine_id, {})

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
            self._capabilities.pop(machine_id, None)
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

    def call_sync(
        self, machine_id: str, method: str, params: dict[str, Any], timeout: float = 65,
    ) -> Any:
        """RPC síncrono para threads de outros processos (worker/processos da API).

        No mesmo processo usa o loop capturado; fora dele, pede à API pelo
        endpoint interno (o WebSocket com o computador mora lá).
        """
        if self._loop is not None and self.connected(machine_id):
            future = asyncio.run_coroutine_threadsafe(
                self.call(machine_id, method, params, timeout), self._loop)
            return future.result(timeout + 10)
        base_url = os.getenv("DESKTOP_API_URL", "http://api:8000").rstrip("/")
        token = os.getenv("BROWSER_TOKEN", "")
        try:
            with httpx.Client(timeout=timeout + 15, trust_env=False) as client:
                response = client.post(
                    f"{base_url}/api/internal/desktop/rpc",
                    headers={"X-Dot-Request": "1", "X-Browser-Token": token},
                    json={"machine_id": machine_id, "method": method,
                          "params": params, "timeout": timeout},
                )
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise DesktopOffline("O computador não respondeu pela ponte.") from exc
        if payload.get("ok"):
            return payload.get("result")
        error = payload.get("error") or {}
        if int(error.get("status") or 502) == 503:
            raise DesktopOffline(str(error.get("message") or "O computador está offline."))
        raise DesktopRpcError(
            str(error.get("message") or "O computador falhou na ação."),
            int(error.get("status") or 502))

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
                elif kind == "capabilities":
                    caps = packet.get("capabilities")
                    if isinstance(caps, dict):
                        self._capabilities[machine_id] = caps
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
