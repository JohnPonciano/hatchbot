"""Login OAuth 2.1 dos servidores MCP oficiais (Notion, Linear, Asana…).

O caminho é o do padrão MCP: o servidor aponta quem faz o login (RFC 9728), quem faz o login
descreve seus endereços (RFC 8414), o ZaiZai se cadastra sozinho (RFC 7591) e a pessoa autoriza
com PKCE. O token vale só para aquele servidor (RFC 8707) e se renova sozinho.

Toda requisição daqui usa a mesma rede do cliente MCP: HTTPS, endereço público conferido, sem
redirecionamento. As URLs vêm de fora e nunca são confiáveis.
"""

import base64
import hashlib
import json
import logging
import os
import secrets
import time
from collections.abc import Callable
from typing import Any, TypeVar
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit
from uuid import UUID

import httpx

from . import mcp
from .db import Connection, connect
from .integrations import IntegrationOwner
from .secret_store import decrypt_key, encrypt_key

logger = logging.getLogger(__name__)

STATE_SECONDS = 10 * 60
CALLBACK_PATH = "/api/plugins/apps/callback"
CLIENT_PATH = "/api/plugins/apps/client.json"
CLIENT_NAME = "ZaiZai"
MAX_DOCUMENT = 200_000
RENEW_BEFORE = 90
T = TypeVar("T")


class OAuthError(mcp.McpError):
    """`reason` vai na URL de volta, para a tela explicar o que houve sem expor detalhe."""

    def __init__(self, message: str, reason: str = "exchange") -> None:
        super().__init__(message)
        self.reason = reason


class NeedsSetup(OAuthError):
    """O serviço só aceita aplicativos cadastrados antes por quem administra o servidor."""


# ---------------------------------------------------------------- rede


def request(
    method: str, url: str, *, form: dict[str, str] | None = None, body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any], str]:
    """Status, JSON e WWW-Authenticate. Conecta no IP conferido e não segue redirecionamento."""
    target = mcp.check_url(url)
    parts = urlsplit(url)
    sent = {"Accept": "application/json", **(headers or {})}
    extensions: dict[str, Any] = {}
    if not target.internal:
        ip = mcp.resolve_public(target.host, parts.port or 443)
        ip = f"[{ip}]" if ":" in ip else ip
        url = urlunsplit(parts._replace(netloc=f"{ip}:{parts.port or 443}"))
        sent["Host"] = parts.netloc
        extensions["sni_hostname"] = target.host
    try:
        with httpx.Client(timeout=mcp.TIMEOUT, follow_redirects=False, trust_env=False) as client:
            with client.stream(method, url, data=form, json=body, headers=sent,
                               extensions=extensions) as response:
                raw = bytearray()
                for chunk in response.iter_bytes():
                    raw.extend(chunk)
                    if len(raw) > MAX_DOCUMENT:
                        raise OAuthError("O serviço respondeu mais dados do que o permitido.")
    except httpx.HTTPError as exc:
        raise OAuthError("Não consegui falar com o login deste serviço agora.") from exc
    try:
        document = json.loads(bytes(raw))
    except ValueError:
        document = {}
    return (response.status_code, document if isinstance(document, dict) else {},
            response.headers.get("www-authenticate", ""))


# ---------------------------------------------------------------- descoberta


def _well_known(url: str, name: str) -> list[str]:
    """O padrão põe o caminho depois do .well-known; alguns servidores usam só a raiz."""
    parts = urlsplit(url)
    origin, path = f"{parts.scheme}://{parts.netloc}", parts.path.rstrip("/")
    return list(dict.fromkeys([f"{origin}/.well-known/{name}{path}", f"{origin}/.well-known/{name}"]))


def _origin(url: str) -> tuple[str, str]:
    parts = urlsplit(url)
    return parts.scheme, parts.netloc.lower()


def _document(url: str) -> dict[str, Any]:
    try:
        status, document, _ = request("GET", url)
    except mcp.McpError:
        return {}
    return document if status == 200 else {}


def _texts(value: Any) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def discover(server_url: str) -> dict[str, Any]:
    """Quem faz o login deste servidor, com que endereços e permissões."""
    _, _, challenge = request("POST", server_url, body={
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": mcp.PROTOCOL_VERSION, "capabilities": {},
                   "clientInfo": mcp.CLIENT_INFO},
    }, headers={"Accept": "application/json, text/event-stream"})
    hinted = mcp._resource_metadata(challenge)
    resource: dict[str, Any] = {}
    for url in ([hinted] if hinted else []) + _well_known(server_url, "oauth-protected-resource"):
        found = _document(url)
        # Um servidor só pode falar por si: metadados de outro endereço levariam o token para lá.
        if found and _origin(str(found.get("resource") or server_url)) == _origin(server_url):
            resource = found
            break
    issuers = _texts(resource.get("authorization_servers"))
    issuer = issuers[0] if issuers else "{}://{}".format(*_origin(server_url))
    meta: dict[str, Any] = {}
    openid = issuer.rstrip("/") + "/.well-known/openid-configuration"
    for url in [*_well_known(issuer, "oauth-authorization-server"),
                *_well_known(issuer, "openid-configuration"), openid,
                # A Omie só responde com a barra no fim, e aqui não se segue redirecionamento.
                issuer.rstrip("/") + "/.well-known/oauth-authorization-server/"]:
        found = _document(url)
        if found and str(found.get("issuer") or "").rstrip("/") == issuer.rstrip("/"):
            meta = found
            break
    for key in ("authorization_endpoint", "token_endpoint"):
        if not isinstance(meta.get(key), str):
            raise OAuthError("Este serviço não informou como fazer o login.")
        mcp.check_url(meta[key])
    if "S256" not in _texts(meta.get("code_challenge_methods_supported")):
        raise OAuthError("O login deste serviço não tem a proteção exigida (PKCE).")
    scopes = _texts(resource.get("scopes_supported"))
    offered = _texts(meta.get("scopes_supported"))
    if "offline_access" in offered and "offline_access" not in scopes and scopes:
        scopes = [*scopes, "offline_access"]
    return {
        "issuer": meta["issuer"],
        "authorization_endpoint": meta["authorization_endpoint"],
        "token_endpoint": meta["token_endpoint"],
        "registration_endpoint": meta.get("registration_endpoint"),
        "revocation_endpoint": meta.get("revocation_endpoint"),
        # Sem a lista, o padrão (RFC 8414) manda supor client_secret_basic.
        "auth_methods": _texts(meta.get("token_endpoint_auth_methods_supported")) or ["client_secret_basic"],
        "metadata_client": meta.get("client_id_metadata_document_supported") is True,
        "iss_required": meta.get("authorization_response_iss_parameter_supported") is True,
        "resource": str(resource.get("resource") or server_url),
        "scope": " ".join(scopes),
    }


# ---------------------------------------------------------------- cadastro do ZaiZai


def _auth_method(offered: list[str]) -> str:
    for method in ("none", "client_secret_post", "client_secret_basic"):
        if method in offered:
            return method
    raise OAuthError("O login deste serviço usa um formato que ainda não aceitamos.")


def client_document(base: str) -> dict[str, Any]:
    """Cadastro publicado em CLIENT_PATH, para serviços que leem a URL em vez de registrar."""
    return {
        "client_id": base + CLIENT_PATH, "client_name": CLIENT_NAME, "client_uri": base,
        "redirect_uris": [base + CALLBACK_PATH], "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"], "token_endpoint_auth_method": "none",
    }


def configured_client(app: str) -> dict[str, str] | None:
    """Aplicativo cadastrado à mão: MCP_OAUTH_SLACK_CLIENT_ID e MCP_OAUTH_SLACK_CLIENT_SECRET."""
    prefix = f"MCP_OAUTH_{app.upper().replace('-', '_')}"
    client_id = os.getenv(f"{prefix}_CLIENT_ID", "").strip()
    if not client_id:
        return None
    return {"client_id": client_id, "client_secret": os.getenv(f"{prefix}_CLIENT_SECRET", "").strip()}


def _client(conn: Connection, app: str, found: dict[str, Any], base: str) -> dict[str, str]:
    offered = found["auth_methods"]
    configured = configured_client(app)
    if configured:
        methods = [item for item in offered if item != "none"] if configured["client_secret"] else offered
        return {**configured, "method": _auth_method(methods or ["client_secret_post"])}
    redirect = base + CALLBACK_PATH
    with conn.transaction():
        row = conn.execute(
            "SELECT encrypted_client FROM mcp_oauth_clients WHERE issuer = %s AND redirect_uri = %s",
            (found["issuer"], redirect),
        ).fetchone()
    if row:
        return json.loads(decrypt_key(f"mcp-client:{found['issuer']}", row["encrypted_client"]))
    if not isinstance(found["registration_endpoint"], str):
        if found["metadata_client"] and base.startswith("https://"):
            return {"client_id": base + CLIENT_PATH, "client_secret": "", "method": "none"}
        raise NeedsSetup("Este serviço exige um aplicativo cadastrado por quem administra o ZaiZai.",
                         "setup")
    method = _auth_method(offered)
    wanted = {key: value for key, value in client_document(base).items() if key != "client_id"}
    wanted["token_endpoint_auth_method"] = method
    if found["scope"]:
        wanted["scope"] = found["scope"]
    status, created, _ = request("POST", found["registration_endpoint"], body=wanted)
    client_id = created.get("client_id")
    if status not in (200, 201) or not isinstance(client_id, str) or not client_id:
        logger.warning("registro oauth recusado app=%s status=%s erro=%s", app, status,
                       str(created.get("error") or "")[:80])
        raise NeedsSetup("Este serviço não aceitou o cadastro automático do ZaiZai.", "setup")
    client = {"client_id": client_id, "client_secret": str(created.get("client_secret") or ""),
              "method": str(created.get("token_endpoint_auth_method") or method)}
    with conn.transaction():
        conn.execute(
            """INSERT INTO mcp_oauth_clients (issuer, redirect_uri, encrypted_client) VALUES (%s, %s, %s)
               ON CONFLICT (issuer, redirect_uri) DO UPDATE SET encrypted_client = EXCLUDED.encrypted_client""",
            (found["issuer"], redirect, encrypt_key(f"mcp-client:{found['issuer']}", json.dumps(client))),
        )
    return client


# ---------------------------------------------------------------- login


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _flow_scope(owner: IntegrationOwner, state_hash: str) -> str:
    return f"{owner.company_id}:{owner.user_id}:mcp-login:{state_hash}"


def start(
    conn: Connection, owner: IntegrationOwner, app: str, server_url: str, base: str,
    approval_id: UUID | None = None,
) -> str:
    """Prepara o login e devolve a página do serviço que a pessoa vai abrir."""
    found = discover(server_url)
    client = _client(conn, app, found, base)
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    flow = {**{key: found[key] for key in ("issuer", "token_endpoint", "revocation_endpoint", "resource",
                                           "iss_required")},
            "client": client, "verifier": verifier, "redirect_uri": base + CALLBACK_PATH}
    state_hash = _hash(state)
    with conn.transaction():
        conn.execute("DELETE FROM mcp_oauth_states WHERE expires_at <= clock_timestamp()")
        conn.execute(
            """INSERT INTO mcp_oauth_states (state_hash, company_id, user_id, app, encrypted_flow,
                   approval_id, expires_at)
               VALUES (%s, %s, %s, %s, %s,
                   (SELECT a.id FROM approvals a JOIN conversations c ON c.id = a.conversation_id
                    WHERE a.id = %s AND c.company_id = %s AND c.user_id = %s),
                   clock_timestamp() + %s * interval '1 second')""",
            (state_hash, owner.company_id, owner.user_id, app,
             encrypt_key(_flow_scope(owner, state_hash), json.dumps(flow)),
             approval_id, owner.company_id, owner.user_id, STATE_SECONDS),
        )
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    parts = urlsplit(found["authorization_endpoint"])
    query = parse_qsl(parts.query) + [
        ("response_type", "code"), ("client_id", client["client_id"]),
        ("redirect_uri", flow["redirect_uri"]), ("state", state), ("code_challenge", challenge),
        ("code_challenge_method", "S256"), ("resource", found["resource"]),
    ] + ([("scope", found["scope"])] if found["scope"] else [])
    return urlunsplit(parts._replace(query=urlencode(query)))


def take(conn: Connection, owner: IntegrationOwner, state: str) -> dict[str, Any]:
    """Consome o login em andamento desta pessoa. Vale uma vez, mesmo se o resto falhar."""
    state_hash = _hash(state)
    with conn.transaction():
        row = conn.execute(
            """DELETE FROM mcp_oauth_states WHERE state_hash = %s AND company_id = %s AND user_id = %s
                   AND expires_at > clock_timestamp() RETURNING app, encrypted_flow, approval_id""",
            (state_hash, owner.company_id, owner.user_id),
        ).fetchone()
    if row is None:
        raise OAuthError("O login expirou. Comece de novo.", "expired")
    return {"app": row["app"], "approval_id": row["approval_id"],
            **json.loads(decrypt_key(_flow_scope(owner, state_hash), row["encrypted_flow"]))}


def _token(login: dict[str, Any], form: dict[str, str]) -> dict[str, Any]:
    client = login["client"]
    form = {**form, "resource": login["resource"], "client_id": client["client_id"]}
    headers = {}
    if client["method"] == "client_secret_basic":
        # RFC 6749 §2.3.1: id e segredo vão codificados antes do base64.
        pair = f"{quote(client['client_id'], safe='')}:{quote(client['client_secret'], safe='')}"
        headers["Authorization"] = "Basic " + base64.b64encode(pair.encode()).decode()
        form.pop("client_id")
    elif client["client_secret"]:
        form["client_secret"] = client["client_secret"]
    status, answer, _ = request("POST", login["token_endpoint"], form=form, headers=headers)
    access = answer.get("access_token")
    if status != 200 or not isinstance(access, str) or not access:
        error = str(answer.get("error") or "")[:60]
        logger.warning("token oauth recusado issuer=%s status=%s erro=%s", login["issuer"], status, error)
        raise OAuthError("O serviço recusou a conexão. Conecte de novo.",
                         error if error in ("invalid_client", "invalid_grant") else "exchange")
    try:
        lifetime = int(answer.get("expires_in") or 0)
    except (TypeError, ValueError):
        lifetime = 0
    return {
        "access": access,
        # O serviço pode trocar o de renovação a cada uso; se não mandar outro, vale o mesmo.
        "refresh": str(answer.get("refresh_token") or login.get("refresh") or ""),
        "expires_at": time.time() + max(60, lifetime) if lifetime else None,
    }


def finish(conn: Connection, flow: dict[str, Any], code: str, iss: str) -> dict[str, Any]:
    """Troca o código pelo acesso. O resultado é o que fica guardado em `encrypted_oauth`."""
    if (iss and iss.rstrip("/") != flow["issuer"].rstrip("/")) or (flow["iss_required"] and not iss):
        raise OAuthError("A resposta do login veio de outro endereço.")
    try:
        tokens = _token(flow, {"grant_type": "authorization_code", "code": code,
                               "code_verifier": flow["verifier"], "redirect_uri": flow["redirect_uri"]})
    except OAuthError as exc:
        if exc.reason == "invalid_client":
            # O serviço esqueceu o nosso cadastro: a próxima tentativa registra outro.
            with conn.transaction():
                conn.execute("DELETE FROM mcp_oauth_clients WHERE issuer = %s AND redirect_uri = %s",
                             (flow["issuer"], flow["redirect_uri"]))
        raise
    return {**{key: flow[key] for key in ("issuer", "token_endpoint", "revocation_endpoint", "resource",
                                          "client")}, **tokens}


# ---------------------------------------------------------------- uso


def _login_scope(owner: IntegrationOwner, server_id: UUID) -> str:
    return mcp.scope(owner, server_id) + ":oauth"


def seal(owner: IntegrationOwner, server_id: UUID, login: dict[str, Any]) -> str:
    return encrypt_key(_login_scope(owner, server_id), json.dumps(login))


def unseal(owner: IntegrationOwner, server_id: UUID, sealed: str) -> dict[str, Any]:
    return json.loads(decrypt_key(_login_scope(owner, server_id), sealed))


def access_token(owner: IntegrationOwner, server_id: UUID, rejected: str = "") -> str:
    """Token válido agora. `rejected` é o que o servidor acabou de recusar e precisa ser trocado.

    Usa conexão própria: quem chama está fora de transação, e a renovação precisa da linha trancada
    porque vários serviços invalidam o token de renovação anterior a cada uso.
    """
    failure: OAuthError | None = None
    with connect() as conn, conn.transaction():
        row = conn.execute(
            """SELECT name, encrypted_oauth FROM mcp_servers
               WHERE id = %s AND company_id = %s AND user_id = %s FOR NO KEY UPDATE""",
            (server_id, owner.company_id, owner.user_id),
        ).fetchone()
        if row is None or not row["encrypted_oauth"]:
            raise OAuthError("Esta conexão foi removida.")
        login = unseal(owner, server_id, row["encrypted_oauth"])
        expired = login["expires_at"] is not None and login["expires_at"] - RENEW_BEFORE < time.time()
        if not expired and login["access"] != rejected:
            return login["access"]
        again = f"A conexão com {row['name']} expirou. Conecte de novo em Integrações."
        try:
            if not login["refresh"]:
                raise OAuthError(again, "invalid_grant")
            login.update(_token(login, {"grant_type": "refresh_token", "refresh_token": login["refresh"]}))
            conn.execute("UPDATE mcp_servers SET encrypted_oauth = %s, last_error = NULL WHERE id = %s",
                         (seal(owner, server_id, login), server_id))
            return login["access"]
        except OAuthError as exc:
            # Recusa definitiva marca a conexão na tela; queda de rede não.
            failure = exc
            if exc.reason in ("invalid_grant", "invalid_client"):
                failure = OAuthError(again, exc.reason)
                conn.execute("UPDATE mcp_servers SET last_error = %s WHERE id = %s", (again, server_id))
    raise failure


def with_access(owner: IntegrationOwner, server_id: UUID, use: Callable[[dict[str, str]], T]) -> T:
    """Roda `use` com o acesso em dia. Um 401 renova e repete uma vez: o servidor recusou antes de agir."""
    token = access_token(owner, server_id)
    try:
        return use({"Authorization": f"Bearer {token}"})
    except mcp.McpAuthError:
        token = access_token(owner, server_id, rejected=token)
        return use({"Authorization": f"Bearer {token}"})


def revoke(login: dict[str, Any]) -> None:
    """Avisa o serviço que a conexão acabou. A cópia local some de qualquer jeito."""
    endpoint, client = login.get("revocation_endpoint"), login["client"]
    if not isinstance(endpoint, str):
        return
    form = {"token": login["refresh"] or login["access"], "client_id": client["client_id"]}
    if client["client_secret"]:
        form["client_secret"] = client["client_secret"]
    try:
        request("POST", endpoint, form=form)
    except mcp.McpError:
        pass
