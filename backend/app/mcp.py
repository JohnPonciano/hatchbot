"""Servidores MCP (Model Context Protocol) como ferramentas dos bots.

Fala o transporte Streamable HTTP (JSON-RPC por POST, resposta em JSON ou SSE). Cada pessoa
cadastra os próprios servidores; cada bot usa só os que o dono ligou para ele. Ferramentas
marcadas como só leitura (readOnlyHint) rodam direto; as outras pedem aprovação no chat.

Rede: só HTTPS para endereços públicos, com a conexão presa ao IP conferido (sem DNS rebinding
e sem redirecionamento). Endereços internos só entram se o operador listar o host em
MCP_ALLOWED_HOSTS, e só quando a empresa permite APIs externas ou o host é interno.
"""

import ipaddress
import json
import logging
import os
import re
import socket
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated, Any, TypeVar
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator
from psycopg.types.json import Jsonb

from .db import Connection
from .integrations import IntegrationOwner
from .providers import ToolResult, ToolSpec
from .secret_store import decrypt_key, encrypt_key

logger = logging.getLogger(__name__)
T = TypeVar("T")

PROTOCOL_VERSION = "2025-06-18"
CLIENT_INFO = {"name": "ZaiZai", "version": "1.0"}
MAX_SERVERS = 40
MAX_TOOLS = 64
MAX_RESPONSE = 1_000_000
RESULT_LIMIT = 6000
TIMEOUT = httpx.Timeout(25, connect=6)
HEADER_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9-]{0,40}$")
TOOL_NAME = re.compile(r"^[A-Za-z0-9_.\-/]{1,128}$")
# Cabeçalhos que o cliente controla; o token nunca os substitui.
RESERVED_HEADERS = {
    "host", "content-type", "accept", "content-length", "mcp-session-id",
    "mcp-protocol-version", "connection", "transfer-encoding",
}


class McpError(Exception):
    pass


class McpAuthError(McpError):
    """O servidor recusou a credencial (401), antes de executar qualquer coisa."""


def clean_token(value: SecretStr | None) -> SecretStr | None:
    token = value.get_secret_value().strip() if value is not None else ""
    if not token:
        return None
    if any(not 32 <= ord(char) <= 126 for char in token):
        raise ValueError("O token deve ser uma única linha.")
    return SecretStr(token)


class ServerInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]
    token_header: Annotated[str, StringConstraints(strip_whitespace=True, max_length=41)] = "Authorization"
    token: Annotated[SecretStr, Field(max_length=4096)] | None = None
    clear_token: bool = False

    @field_validator("token_header")
    @classmethod
    def valid_header(cls, value: str) -> str:
        value = value or "Authorization"
        if not HEADER_NAME.fullmatch(value) or value.lower() in RESERVED_HEADERS:
            raise ValueError("Use um nome de cabeçalho simples, como Authorization ou X-Api-Key.")
        return value

    @field_validator("token")
    @classmethod
    def valid_token(cls, value: SecretStr | None) -> SecretStr | None:
        return clean_token(value)


# ---------------------------------------------------------------- rede


def allowed_hosts() -> set[str]:
    return {
        host.strip().lower() for host in os.getenv("MCP_ALLOWED_HOSTS", "").split(",") if host.strip()
    }


def public_ip(value: str) -> bool:
    address = ipaddress.ip_address(value)
    if isinstance(address, ipaddress.IPv6Address):
        return (
            address in ipaddress.ip_network("2000::/3")
            and address.is_global and not address.is_multicast and address.sixtofour is None
        )
    return address.is_global and not address.is_multicast and not address.is_reserved


@dataclass(frozen=True)
class Target:
    url: str
    host: str
    internal: bool


def check_url(raw: str) -> Target:
    """Valida o endereço do servidor. Não resolve DNS: isso acontece a cada conexão."""
    try:
        if any(ord(char) < 33 for char in raw):
            raise ValueError
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower()
        if not host or parts.username is not None or parts.password is not None or parts.fragment:
            raise ValueError
        port = parts.port
    except ValueError as exc:
        raise McpError("Informe a URL completa do servidor MCP, como https://exemplo.com/mcp.") from exc
    internal = host in allowed_hosts()
    if parts.scheme != "https" and not (internal and parts.scheme == "http"):
        raise McpError("Use HTTPS. Endereços HTTP só valem para hosts liberados em MCP_ALLOWED_HOSTS.")
    if not internal:
        literal = None
        try:
            literal = ipaddress.ip_address(host)
        except ValueError:
            pass
        if (literal is not None and not public_ip(str(literal))) or host == "localhost" \
                or host.endswith((".internal", ".local", ".localhost")) or "." not in host:
            raise McpError(
                "Esse endereço é interno. Peça ao administrador do servidor para incluir o host em "
                "MCP_ALLOWED_HOSTS."
            )
    if port is not None and not 1 <= port <= 65535:
        raise McpError("Porta inválida na URL do servidor MCP.")
    return Target(raw, host, internal)


def resolve_public(host: str, port: int) -> str:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise McpError(f"Não encontrei o servidor {host}.") from exc
    addresses = [str(info[4][0]) for info in infos]
    # Resposta mista (pública e privada) é recusada: nunca resolvemos de novo para conectar.
    if not addresses or any(not public_ip(address) for address in addresses):
        raise McpError("O servidor MCP precisa estar em um endereço público da internet.")
    return addresses[0]


def body_from_sse(text: str, request_id: int) -> dict[str, Any] | None:
    data: list[str] = []
    for line in [*text.splitlines(), ""]:
        if line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))
        elif not line and data:
            try:
                message = json.loads("\n".join(data))
            except ValueError:
                message = None
            data = []
            if isinstance(message, dict) and message.get("id") == request_id and (
                "result" in message or "error" in message
            ):
                return message
    return None


@dataclass(frozen=True)
class HttpReply:
    status: int
    content_type: str
    body: bytes = field(repr=False)
    www_authenticate: str = ""


def _error_detail(reply: HttpReply) -> str:
    """Mensagem de erro do corpo (JSON do provedor), curta, para explicar a recusa."""
    try:
        body = json.loads(reply.body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return ""
    if not isinstance(body, dict):
        return ""
    error = body.get("error")
    if isinstance(error, dict) and isinstance(error.get("message"), str):
        return error["message"][:200]
    for key in ("message", "title", "detail"):
        if isinstance(body.get(key), str):
            return body[key][:200]
    return ""


def _resource_metadata(www_authenticate: str) -> str:
    """URL de descoberta OAuth do cabeçalho WWW-Authenticate (padrão MCP/OAuth 2.1)."""
    match = re.search(r'resource_metadata="([^"]+)"', www_authenticate)
    return match.group(1)[:300] if match else ""


@dataclass
class Client:
    """Uma sessão MCP curta: initialize, uso e encerramento."""

    target: Target
    headers: dict[str, str] = field(default_factory=dict, repr=False)
    session_id: str | None = None
    next_id: int = 0
    http: httpx.Client | None = None
    pinned: str | None = None
    # Versão negociada no initialize; antes dele, a que oferecemos.
    protocol_version: str = PROTOCOL_VERSION
    _initializing: bool = False

    def __enter__(self) -> "Client":
        self.http = httpx.Client(timeout=TIMEOUT, follow_redirects=False, trust_env=False)
        if not self.target.internal:
            parts = urlsplit(self.target.url)
            self.pinned = resolve_public(self.target.host, parts.port or 443)
        try:
            self.initialize()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *_: object) -> None:
        if self.session_id:
            try:
                self.send("DELETE", None)
            except McpError:
                pass
        self.close()

    def close(self) -> None:
        if self.http is not None:
            self.http.close()
            self.http = None

    def send(self, method: str, payload: dict[str, Any] | None) -> "HttpReply":
        assert self.http is not None
        parts = urlsplit(self.target.url)
        url = self.target.url
        extensions: dict[str, Any] = {}
        headers = {
            **self.headers,
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": self.protocol_version,
        }
        if self.pinned:
            # Conecta no IP conferido; o certificado continua validado pelo nome do host.
            ip = f"[{self.pinned}]" if ":" in self.pinned else self.pinned
            url = urlunsplit(parts._replace(netloc=f"{ip}:{parts.port or 443}"))
            headers["Host"] = parts.netloc
            extensions["sni_hostname"] = self.target.host
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        try:
            with self.http.stream(
                method, url, headers=headers, extensions=extensions, json=payload,
            ) as response:
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_RESPONSE:
                        raise McpError("O servidor MCP respondeu mais dados do que o permitido.")
        except httpx.TimeoutException as exc:
            raise McpError("O servidor MCP demorou demais para responder.") from exc
        except httpx.HTTPError as exc:
            raise McpError("Não consegui conectar ao servidor MCP.") from exc
        session = response.headers.get("mcp-session-id")
        if session and not self.session_id and len(session) <= 256 and session.isascii():
            # O id de sessão chega na resposta do initialize e acompanha as chamadas seguintes.
            self.session_id = session
        return HttpReply(response.status_code, response.headers.get("content-type", ""), bytes(body),
                         response.headers.get("www-authenticate", ""))

    def _send_request(self, method: str, params: dict[str, Any]) -> tuple[HttpReply, int]:
        self.next_id += 1
        request_id = self.next_id
        reply = self.send(
            "POST", {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        )
        return reply, request_id

    def rpc(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        reply, request_id = self._send_request(method, params)
        if (reply.status == 404 and self.session_id and method != "initialize"
                and not self._initializing):
            # Balanceador trocou a sessão no meio: re-initialize uma vez e repete o pedido.
            self.session_id = None
            self.initialize()
            reply, request_id = self._send_request(method, params)
        status = reply.status
        if status in (401, 403):
            refused = McpAuthError if status == 401 else McpError
            metadata = _resource_metadata(reply.www_authenticate)
            if metadata:
                raise refused(
                    f"O servidor MCP exige login OAuth (HTTP {status}). Descoberta: {metadata}. "
                    "Procure o serviço em Integrações ou cole um token de acesso válido.")
            detail = _error_detail(reply)
            suffix = f" {detail}" if detail else ""
            raise refused(f"O servidor MCP recusou o acesso (HTTP {status}). Confira o token.{suffix}")
        if status == 404 and self.session_id:
            raise McpError("A sessão com o servidor MCP expirou. Tente de novo.")
        if 300 <= status < 400:
            raise McpError("O servidor MCP tentou redirecionar. Use a URL final do servidor.")
        if status >= 400:
            raise McpError(f"O servidor MCP respondeu HTTP {status}.")
        kind = reply.content_type.split(";")[0].strip().lower()
        message: dict[str, Any] | None
        try:
            text = reply.body.decode("utf-8")
            if kind == "text/event-stream":
                message = body_from_sse(text, request_id)
            else:
                body = json.loads(text)
                if isinstance(body, list):
                    body = next((item for item in body if isinstance(item, dict)
                                 and item.get("id") == request_id), None)
                message = body if isinstance(body, dict) else None
        except ValueError:
            message = None
        if message is None:
            raise McpError("O servidor MCP respondeu fora do protocolo.")
        if "error" in message:
            error = message["error"] if isinstance(message["error"], dict) else {}
            detail = str(error.get("message") or "erro sem descrição")[:300]
            raise McpError(f"O servidor MCP recusou: {detail}")
        result = message.get("result")
        if not isinstance(result, dict):
            raise McpError("O servidor MCP respondeu fora do protocolo.")
        return result

    def initialize(self) -> None:
        self._initializing = True
        try:
            result = self.rpc("initialize", {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": CLIENT_INFO,
            })
        finally:
            self._initializing = False
        # O servidor responde a versão que ele fala; as próximas chamadas a usam.
        version = result.get("protocolVersion")
        if isinstance(version, str) and version and len(version) <= 32:
            self.protocol_version = version
        self.notify("notifications/initialized")

    def notify(self, method: str) -> None:
        self.send("POST", {"jsonrpc": "2.0", "method": method})

    def list_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        cursor = None
        for _ in range(5):
            result = self.rpc("tools/list", {"cursor": cursor} if cursor else {})
            for tool in result.get("tools") or []:
                spec = tool_spec(tool)
                if spec:
                    tools.append(spec)
            cursor = result.get("nextCursor")
            if not cursor or len(tools) >= MAX_TOOLS:
                break
        return tools[:MAX_TOOLS]

    def call_raw(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Resultado cru do tools/call (quem formata texto/estrutura decide o resto)."""
        return self.rpc("tools/call", {"name": name, "arguments": arguments})

    def call(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        result = self.call_raw(name, arguments)
        return result_text(result), bool(result.get("isError"))


def tool_spec(tool: Any) -> dict[str, Any] | None:
    if not isinstance(tool, dict) or not isinstance(tool.get("name"), str):
        return None
    name = tool["name"]
    if not TOOL_NAME.fullmatch(name):
        return None
    raw_schema = tool.get("inputSchema")
    schema: dict[str, Any] = raw_schema if isinstance(raw_schema, dict) else {}
    if len(json.dumps(schema)) > 4000:
        # Esquema enorme: guarda só os nomes dos campos para o modelo.
        raw_properties = schema.get("properties")
        properties: dict[str, Any] = raw_properties if isinstance(raw_properties, dict) else {}
        schema = {"type": "object", "properties": {key: {} for key in list(properties)[:40]}}
    raw_annotations = tool.get("annotations")
    annotations: dict[str, Any] = raw_annotations if isinstance(raw_annotations, dict) else {}
    return {
        "name": name,
        "title": str(tool.get("title") or annotations.get("title") or "")[:120],
        "description": str(tool.get("description") or "")[:600],
        "input_schema": schema,
        "read_only": annotations.get("readOnlyHint") is True,
    }


def result_text(result: dict[str, Any]) -> str:
    parts: list[str] = []
    for item in result.get("content") or []:
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind == "text" and isinstance(item.get("text"), str):
            parts.append(item["text"])
        elif kind == "resource" and isinstance(item.get("resource"), dict):
            resource = item["resource"]
            parts.append(str(resource.get("text") or f"[arquivo {resource.get('uri', '')}]"))
        elif kind == "resource_link":
            parts.append(f"[link {item.get('name') or ''} {item.get('uri') or ''}]".strip())
        elif kind in ("image", "audio"):
            parts.append(f"[{'imagem' if kind == 'image' else 'áudio'} recebido]")
    if not parts and "structuredContent" in result:
        parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
    text = "\n".join(parts).strip() or "(sem conteúdo)"
    if len(text) > RESULT_LIMIT:
        text = text[:RESULT_LIMIT] + "\n…(resultado cortado)"
    return text


# ---------------------------------------------------------------- armazenamento


def scope(owner: IntegrationOwner, server_id: UUID) -> str:
    return f"{owner.company_id}:{owner.user_id}:mcp:{server_id}"


def public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "name": row["name"],
        "url": row["url"],
        "token_header": row["token_header"],
        "has_token": row["encrypted_token"] is not None,
        "tools": [
            {key: tool.get(key) for key in ("name", "title", "description", "read_only")}
            for tool in row["tools"]
        ],
        "synced_at": row["synced_at"].isoformat() if row["synced_at"] else None,
        "last_error": row["last_error"],
        "app": row["app"],
        "bot_ids": [str(bot_id) for bot_id in row.get("bot_ids") or []],
    }


COLUMNS = """s.id, s.name, s.url, s.token_header, s.encrypted_token, s.tools, s.synced_at,
             s.last_error, s.app, s.encrypted_oauth, COALESCE((SELECT array_agg(b.bot_id ORDER BY b.bot_id)
                 FROM bot_mcp_servers b WHERE b.server_id = s.id), '{}') AS bot_ids"""


def listing(conn: Connection, owner: IntegrationOwner) -> list[dict[str, Any]]:
    rows = conn.execute(
        f"""SELECT {COLUMNS} FROM mcp_servers s
            WHERE s.company_id = %s AND s.user_id = %s ORDER BY lower(s.name), s.id""",
        (owner.company_id, owner.user_id),
    ).fetchall()
    return [public(row) for row in rows]


def owned(conn: Connection, owner: IntegrationOwner, server_id: UUID, *, lock: bool = False) -> dict:
    row = conn.execute(
        f"""SELECT {COLUMNS} FROM mcp_servers s
            WHERE s.id = %s AND s.company_id = %s AND s.user_id = %s"""
        + (" FOR UPDATE OF s" if lock else ""),
        (server_id, owner.company_id, owner.user_id),
    ).fetchone()
    if row is None:
        raise LookupError("Servidor MCP não encontrado.")
    return row


def headers_for(owner: IntegrationOwner, row: dict[str, Any], token: str | None = None) -> dict[str, str]:
    if token is None and row.get("encrypted_token"):
        token = decrypt_key(scope(owner, row["id"]), row["encrypted_token"])
    if not token:
        return {}
    header = row["token_header"]
    if header.lower() == "authorization" and " " not in token:
        token = f"Bearer {token}"
    return {header: token}


def connected(
    owner: IntegrationOwner, row: dict[str, Any], target: Target, use: Callable[[Client], T],
) -> T:
    """Abre a sessão com a credencial da linha: token colado ou login renovável do serviço."""
    def session(headers: dict[str, str]) -> T:
        with Client(target, headers) as client:
            return use(client)

    if row.get("encrypted_oauth"):
        from . import mcp_oauth

        return mcp_oauth.with_access(owner, row["id"], session)
    return session(headers_for(owner, row))


def usable(target: Target, allow_external_ai: bool) -> bool:
    return target.internal or allow_external_ai


def fetch_tools(target: Target, headers: dict[str, str]) -> list[dict[str, Any]]:
    with Client(target, headers) as client:
        return client.list_tools()


def save(
    conn: Connection, owner: IntegrationOwner, payload: ServerInput, allow_external_ai: bool,
    server_id: UUID | None = None,
) -> dict[str, Any]:
    """Cria ou altera um servidor e já lê as ferramentas dele. Falha de conexão não salva."""
    target = check_url(payload.url)
    if not usable(target, allow_external_ai):
        raise McpError("O administrador desligou as APIs externas. Só servidores internos liberados.")
    with conn.transaction():
        existing = owned(conn, owner, server_id, lock=True) if server_id else None
        if existing and existing["app"]:
            raise McpError(f"{existing['name']} veio do catálogo. Desconecte e conecte de novo por lá.")
        if existing is None:
            counted = conn.execute(
                "SELECT count(*) AS n FROM mcp_servers WHERE company_id = %s AND user_id = %s",
                (owner.company_id, owner.user_id),
            ).fetchone()
            if counted and counted["n"] >= MAX_SERVERS:
                raise McpError(f"Dá para cadastrar até {MAX_SERVERS} servidores MCP.")
        clash = conn.execute(
            """SELECT 1 FROM mcp_servers WHERE company_id = %s AND user_id = %s
                   AND lower(name) = lower(%s) AND id IS DISTINCT FROM %s""",
            (owner.company_id, owner.user_id, payload.name, server_id),
        ).fetchone()
        if clash:
            raise McpError("Já existe um servidor MCP com esse nome.")
        token: str | None = None
        if payload.token is not None:
            token = payload.token.get_secret_value()
        elif existing and existing["encrypted_token"] and not payload.clear_token \
                and existing["url"] == payload.url:
            token = decrypt_key(scope(owner, existing["id"]), existing["encrypted_token"])
        row = {"id": None, "token_header": payload.token_header, "encrypted_token": None}
    # A conexão acontece fora da transação para não segurar o banco.
    tools = fetch_tools(target, headers_for(owner, row, token or ""))
    with conn.transaction():
        if existing is None:
            created = conn.execute(
                """INSERT INTO mcp_servers (company_id, user_id, name, url, token_header, tools,
                       synced_at)
                   VALUES (%s, %s, %s, %s, %s, %s, clock_timestamp()) RETURNING id""",
                (owner.company_id, owner.user_id, payload.name, payload.url, payload.token_header,
                 Jsonb(tools)),
            ).fetchone()
            assert created is not None
            server_id = created["id"]
        else:
            owned(conn, owner, existing["id"], lock=True)
            conn.execute(
                """UPDATE mcp_servers SET name = %s, url = %s, token_header = %s, tools = %s,
                       synced_at = clock_timestamp(), last_error = NULL
                   WHERE id = %s""",
                (payload.name, payload.url, payload.token_header, Jsonb(tools), existing["id"]),
            )
        assert server_id is not None
        conn.execute(
            "UPDATE mcp_servers SET encrypted_token = %s WHERE id = %s",
            (encrypt_key(scope(owner, server_id), token) if token else None, server_id),
        )
        return public(owned(conn, owner, server_id))


def sync(conn: Connection, owner: IntegrationOwner, server_id: UUID, allow_external_ai: bool) -> dict:
    with conn.transaction():
        row = owned(conn, owner, server_id)
    target = check_url(row["url"])
    if not usable(target, allow_external_ai):
        raise McpError("O administrador desligou as APIs externas. Só servidores internos liberados.")
    try:
        tools = connected(owner, row, target, Client.list_tools)
    except McpError as exc:
        with conn.transaction():
            conn.execute(
                "UPDATE mcp_servers SET last_error = %s WHERE id = %s", (str(exc), server_id)
            )
        raise
    with conn.transaction():
        conn.execute(
            """UPDATE mcp_servers SET tools = %s, synced_at = clock_timestamp(), last_error = NULL
               WHERE id = %s""",
            (Jsonb(tools), server_id),
        )
        return public(owned(conn, owner, server_id))


def delete(conn: Connection, owner: IntegrationOwner, server_id: UUID) -> None:
    with conn.transaction():
        owned(conn, owner, server_id, lock=True)
        conn.execute("DELETE FROM mcp_servers WHERE id = %s", (server_id,))


def set_bot_servers(
    conn: Connection, owner: IntegrationOwner, bot_id: UUID, server_ids: list[UUID]
) -> list[str]:
    """Troca a lista de servidores adicionados à mão. As ferramentas do catálogo têm chave própria
    (`mcp_catalog.link`) e ficam como estão: uma lista antiga da tela não pode religar um acesso retirado."""
    with conn.transaction():
        bot = conn.execute(
            "SELECT 1 FROM bots WHERE id = %s AND company_id = %s AND user_id = %s FOR UPDATE",
            (bot_id, owner.company_id, owner.user_id),
        ).fetchone()
        if bot is None:
            raise LookupError("Bot não encontrado.")
        found = conn.execute(
            """SELECT id, app FROM mcp_servers WHERE id = ANY(%s) AND company_id = %s AND user_id = %s""",
            (server_ids, owner.company_id, owner.user_id),
        ).fetchall()
        if len(found) != len(set(server_ids)):
            raise LookupError("Servidor MCP não encontrado.")
        manual = [row["id"] for row in found if row["app"] is None]
        conn.execute(
            """DELETE FROM bot_mcp_servers b USING mcp_servers s
               WHERE b.bot_id = %s AND s.id = b.server_id AND s.app IS NULL""",
            (bot_id,),
        )
        for server_id in manual:
            conn.execute(
                "INSERT INTO bot_mcp_servers (bot_id, server_id) VALUES (%s, %s)",
                (bot_id, server_id),
            )
        return sorted(str(server_id) for server_id in manual)


@dataclass(frozen=True)
class BotTools:
    specs: list[ToolSpec]
    servers: dict[str, dict[str, Any]]

    def find(self, server: str, tool: str) -> tuple[dict[str, Any], ToolSpec] | None:
        row = self.servers.get(server.casefold())
        if row is None:
            return None
        spec = next((spec for spec in self.specs
                     if spec.server.casefold() == server.casefold() and spec.name == tool), None)
        return (row, spec) if spec else None


def tools_for_bot(
    conn: Connection, owner: IntegrationOwner, bot_id: UUID, allow_external_ai: bool
) -> BotTools:
    rows = conn.execute(
        """SELECT s.id, s.name, s.url, s.token_header, s.encrypted_token, s.encrypted_oauth, s.app, s.tools
           FROM mcp_servers s JOIN bot_mcp_servers b ON b.server_id = s.id
           JOIN bots bot ON bot.id = b.bot_id
           WHERE b.bot_id = %s AND s.company_id = %s AND s.user_id = %s
               AND bot.company_id = s.company_id AND bot.user_id = s.user_id
           ORDER BY lower(s.name)""",
        (bot_id, owner.company_id, owner.user_id),
    ).fetchall()
    specs: list[ToolSpec] = []
    servers: dict[str, dict[str, Any]] = {}
    for row in rows:
        try:
            if not usable(check_url(row["url"]), allow_external_ai):
                continue
        except McpError:
            continue
        servers[row["name"].casefold()] = row
        for tool in row["tools"][:MAX_TOOLS]:
            specs.append(ToolSpec(
                server=row["name"], name=tool["name"],
                description=(tool.get("title") and f"{tool['title']}. {tool['description']}"
                             or tool.get("description", ""))[:400],
                input_schema=tool.get("input_schema") or {}, read_only=bool(tool.get("read_only")),
            ))
    return BotTools(specs, servers)


def clean_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    if len(json.dumps(arguments, ensure_ascii=False)) > 8000:
        raise McpError("Os argumentos da ferramenta passam do limite.")
    return arguments


def run(
    owner: IntegrationOwner, row: dict[str, Any], tool: str, arguments: dict[str, Any],
    allow_external_ai: bool,
) -> ToolResult:
    """Chama a ferramenta. Erros viram resultado com error=True, para o bot explicar."""
    try:
        target = check_url(row["url"])
        if not usable(target, allow_external_ai):
            raise McpError("O administrador desligou as APIs externas.")
        clean = clean_arguments(arguments)
        text, failed = connected(owner, row, target, lambda client: client.call(tool, clean))
    except McpError as exc:
        text, failed = str(exc), True
    return ToolResult(server=row["name"], tool=tool, arguments=arguments, result=text, error=failed)
