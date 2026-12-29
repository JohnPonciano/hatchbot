"""Rotas do catálogo de ferramentas. Importado no fim de `api.py`, que define as dependências."""

import logging
import os
from typing import Annotated
from urllib.parse import urlencode, urlsplit
from uuid import UUID

from fastapi import APIRouter, Cookie, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import Field, SecretStr

from . import access, manifest, mcp, mcp_catalog, mcp_oauth
from .api import DB, CurrentUser, Payload, SessionToken, User, WorkspaceAdmin, mcp_failure, public_base, require_user
from .integrations import IntegrationOwner
from .providers import ProviderError
from .sessions import SESSION_COOKIE

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/plugins/apps")
CALLBACK_COOKIE = "dot_app_callback"
CallbackToken = Annotated[str | None, Cookie(alias=CALLBACK_COOKIE)]


def owner_of(user: User) -> IntegrationOwner:
    return IntegrationOwner(user.company_id, user.id)


def allowed(user: User) -> IntegrationOwner:
    if not user.allow_external_ai:
        raise HTTPException(403, "As integrações externas estão desligadas nesta empresa.")
    return owner_of(user)


def base_url(request: Request) -> str:
    """Endereço do app para a volta do login. O do Google já foi conferido por quem administra."""
    google = urlsplit(os.getenv("GOOGLE_REDIRECT_URI", "").strip())
    if google.scheme and google.netloc:
        return f"{google.scheme}://{google.netloc}"
    found = urlsplit(public_base(request))
    return f"{found.scheme}://{found.netloc}"


class Connect(Payload):
    # Cartão do chat que pediu a ferramenta: na volta do login, a tarefa continua.
    approval_id: UUID | None = Field(default=None, strict=False)


class Token(Payload):
    token: SecretStr = Field(min_length=8, max_length=4096)


class Enabled(Payload):
    enabled: bool


@router.get("")
def apps(conn: DB, user: CurrentUser) -> list[dict]:
    with conn.transaction():
        return mcp_catalog.listing(conn, owner_of(user))


@router.get("/manifests")
def manifests(conn: DB, user: CurrentUser) -> list[dict]:
    """O que cada integração lê, altera e custa, e quanto do limite de hoje já foi."""
    with conn.transaction():
        return manifest.listing(conn, owner_of(user))


class Daily(Payload):
    daily: int = Field(ge=0, le=10000)


@router.post("/manifests/{tool}/daily", status_code=204)
def set_daily(tool: str, payload: Daily, conn: DB, user: WorkspaceAdmin) -> Response:
    try:
        with conn.transaction():
            manifest.set_daily(conn, owner_of(user), tool, payload.daily)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(status_code=204)


@router.get("/client.json")
def client_document(request: Request) -> dict:
    """Cadastro público do ZaiZai para serviços que leem a URL (Client ID Metadata Document)."""
    return mcp_oauth.client_document(base_url(request))


@router.post("/{app_id}/connect")
def connect(app_id: str, payload: Connect, request: Request, response: Response, conn: DB,
            user: CurrentUser) -> dict:
    base = base_url(request)
    try:
        url = mcp_catalog.connect(conn, allowed(user), app_id, base, payload.approval_id)
    except (mcp.McpError, LookupError) as exc:
        raise mcp_failure(exc) from exc
    # O serviço volta por uma navegação externa, que não envia a sessão SameSite=Strict.
    response.set_cookie(
        CALLBACK_COOKIE, request.cookies[SESSION_COOKIE], max_age=mcp_oauth.STATE_SECONDS,
        path=mcp_oauth.CALLBACK_PATH, httponly=True, samesite="lax", secure=base.startswith("https://"),
    )
    return {"url": url}


@router.get("/callback")
def callback(
    conn: DB,
    state: Annotated[str, Query(max_length=200)] = "",
    code: Annotated[str, Query(max_length=4096)] = "",
    iss: Annotated[str, Query(max_length=500)] = "",
    error: Annotated[str, Query(max_length=200)] = "",
    dot_session: SessionToken = None,
    callback_token: CallbackToken = None,
) -> RedirectResponse:
    target = {"plugins": "failed"}
    back = None
    if error:
        target["reason"] = "app-denied" if error == "access_denied" else "app"
    elif not state or not code:
        target["reason"] = "expired"
    else:
        try:
            user = require_user(conn, dot_session or callback_token)
            owner = allowed(user)
            app, card = mcp_catalog.finish(conn, owner, state, code, iss)
            back = access.connected(conn, owner, card) if card is not None else None
            target = {"plugins": "connected", "app": app.id}
        except HTTPException as exc:
            target["reason"] = "disabled" if exc.status_code == 403 else "session"
        except mcp_oauth.OAuthError as exc:
            target["reason"] = "expired" if exc.reason == "expired" else "app"
        except (mcp.McpError, ProviderError) as exc:
            logger.warning("ferramenta conectada mas não respondeu: %s", type(exc).__name__)
            target["reason"] = "app"
    response = RedirectResponse(back or f"/?{urlencode(target)}", status_code=303,
                                headers={"Referrer-Policy": "no-referrer"})
    response.delete_cookie(CALLBACK_COOKIE, path=mcp_oauth.CALLBACK_PATH)
    return response


@router.post("/{app_id}/token", status_code=204)
def token(app_id: str, payload: Token, conn: DB, user: CurrentUser) -> Response:
    value = payload.token.get_secret_value().strip()
    if any(not 33 <= ord(char) <= 126 for char in value):
        raise HTTPException(422, "A chave deve ser uma única linha, sem espaços.")
    try:
        mcp_catalog.use_token(conn, allowed(user), app_id, value)
    except mcp.McpAuthError as exc:
        raise HTTPException(422, "O serviço recusou esta chave. Confira e cole de novo.") from exc
    except (mcp.McpError, LookupError) as exc:
        raise mcp_failure(exc) from exc
    return Response(status_code=204)


@router.post("/{app_id}/bots/{bot_id}", status_code=204)
def bot_access(app_id: str, bot_id: UUID, payload: Enabled, conn: DB, user: CurrentUser) -> Response:
    try:
        with conn.transaction():
            if not mcp_catalog.link(conn, allowed(user), app_id, bot_id, payload.enabled):
                raise LookupError("Conecte esta ferramenta primeiro.")
    except LookupError as exc:
        raise mcp_failure(exc) from exc
    return Response(status_code=204)


@router.delete("/{app_id}", status_code=204)
def disconnect(app_id: str, conn: DB, user: CurrentUser) -> Response:
    try:
        mcp_catalog.disconnect(conn, owner_of(user), app_id)
    except LookupError as exc:
        raise mcp_failure(exc) from exc
    return Response(status_code=204)
