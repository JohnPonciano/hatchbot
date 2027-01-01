import asyncio
import json
import logging
import os
import queue
import re
import secrets
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from email.errors import HeaderParseError
from ipaddress import ip_address
from typing import Annotated, Any, Literal
from urllib.parse import quote, unquote, urlsplit
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Cookie,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Path,
    Query,
    Response,
    WebSocket,
)
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr, StringConstraints
from starlette.requests import Request

from . import (
    access, billing,
    agui, approval_rules, attachments, bot_skills, browser, chat_history, computer, connections, cost_guard, credits, desktop, enterprise, fallback, first_steps, google_plugins, jobs, mcp, memory, pix, platform, platform_tools, profile, progress, push, routines, sessions,
    signups, spaces,
    password_recovery,
    templates, trace, trial, usage, voice, watch, workstation,
)
from .actions import ROUTINE_TITLES, RoutineAction, post
from .auth import demo_mode, token_hash, verify_password
from .autonomy import Level
from .chat import BrowserFallback, append_message, memory_hooks, mentioned, run_turn
from .router import route_turn
from .db import Connection, connect
from .enterprise import (
    AccessInput,
    Email,
    InviteAcceptance,
    InviteInput,
    InvitePreview,
    InviteToken,
    NewInvite,
    PolicyInput,
    Role,
    WorkspaceError,
    accept_invite,
    audit,
    change_access,
    change_ai_policy,
    find_invite,
    issue_invite,
    lock_workspace_admin,
    revoke_invite,
    workspace_overview,
)
from .integrations import (
    IntegrationInput,
    IntegrationInputError,
    IntegrationOwner,
    IntegrationStatus,
    active_integration,
    load_integration,
    local_catalog,
    provider_for_test,
    requested_key,
    save_integration,
    workspace_provider,
)
from .leads import saved_check
from .local_providers import is_local
from .native_providers import list_models
from .providers import (
    HANNI_NAME,
    BotColor,
    BotProfile,
    BotShape,
    ChatContext,
    Browse,
    Delegate,
    DraftContext,
    ModelTier,
    Plugin,
    ProviderError,
    Teammate,
    server_ai_is_local,
    tier_model,
)
from .sessions import ADMIN_SESSION_COOKIE, SESSION_COOKIE, SESSION_SECONDS
from .templates import BotInput
from .turns import ChatTurn, TurnCancelled
from .registration import (
    LocalRegistration,
    RegistrationAcceptance,
    RegistrationRequest,
    complete_local_registration,
    complete_registration,
    local_registration_available,
    mail_settings,
    mail_status,
    registration_enabled,
    registration_settings,
    request_registration,
    send_registration_email,
)

logger = logging.getLogger(__name__)
app = FastAPI(title="Dot", docs_url=None, redoc_url=None, openapi_url=None)
router = APIRouter(prefix="/api")


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    if request.url.path.startswith("/api/templates"):
        errors = exc.errors()
        message = next(
            ("Revise o texto e remova e-mails ou credenciais."
             for error in errors if "remova e-mails" in error["msg"]),
            "Template inválido. Confira o formato e as ferramentas selecionadas.",
        )
        return JSONResponse(status_code=422, content={"detail": message})

    if request.url.path.startswith("/api/integrations"):
        return JSONResponse(
            status_code=422,
            content={"detail": "Confira o provedor, o modelo e o formato da chave."},
        )
    if (
        request.url.path.startswith(("/api/auth/invitations", "/api/auth/registration", "/api/logins"))
        or request.url.path == "/api/login"
    ):
        return JSONResponse(
            status_code=422, content={"detail": "Confira os dados de acesso informados."}
        )
    return await request_validation_exception_handler(request, exc)


@app.exception_handler(WorkspaceError)
async def workspace_error(request: Request, exc: WorkspaceError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})


@app.exception_handler(IntegrationInputError)
async def invalid_integration(request: Request, exc: IntegrationInputError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(ProviderError)
async def integration_provider_error(request: Request, exc: ProviderError) -> JSONResponse:
    return JSONResponse(status_code=502, content={"detail": str(exc)})


def report_error(request: Request, exc: BaseException) -> None:
    """Guarda o erro (com a empresa e a pessoa, se der) para o relatório da Plataforma."""
    company_id = user_id = None
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        try:
            with connect() as conn:
                row = conn.execute(
                    """SELECT u.id, u.company_id FROM sessions s JOIN users u ON u.id = s.user_id
                       WHERE s.token_hash = %s""",
                    (token_hash(token),),
                ).fetchone()
            if row:
                company_id, user_id = row["company_id"], row["id"]
        except psycopg.Error:
            pass
    platform_tools.record_error(
        "api", exc, company_id=company_id, user_id=user_id,
        method=request.method, path=request.url.path,
    )


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logger.error("Erro inesperado em %s", request.url.path, exc_info=exc)
    await asyncio.to_thread(report_error, request, exc)
    return JSONResponse(
        status_code=500, content={"detail": "Algo deu errado do nosso lado. Já registramos o erro."}
    )


@app.exception_handler(psycopg.Error)
async def database_error(request: Request, exc: psycopg.Error) -> JSONResponse:
    logger.error("Falha no Postgres em %s", request.url.path, exc_info=exc)
    await asyncio.to_thread(report_error, request, exc)
    return JSONResponse(
        status_code=503, content={"detail": "O banco está indisponível. Tente de novo."}
    )


@app.middleware("http")
async def private_api(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    # A confirmação de pagamento vem do gateway, autenticada pelo próprio token.
    # Correlação: ecoa o X-Request-Id de quem chamou ou gera um; toda resposta o carrega.
    request_id = request.headers.get("x-request-id") or uuid4().hex
    if (
        request.method not in {"GET", "HEAD", "OPTIONS"}
        and request.headers.get("x-dot-request") != "1"
        and not request.url.path.startswith("/api/billing/")
        # Sistemas de fora entregam avisos aos vigias, autenticados pela chave do vigia.
        and not request.url.path.startswith("/api/hooks/")
    ):
        denied = JSONResponse(status_code=403, content={"detail": "Cabeçalho da aplicação ausente."})
        denied.headers["X-Request-Id"] = request_id
        return denied
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Request-Id"] = request_id
    return response


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Login(Payload):
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=254)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]
    # Mesmo e-mail em mais de uma empresa: o login devolve a lista e o segundo chamado fixa a empresa.
    company_id: Annotated[UUID | None, Field(strict=False)] = None


BotId = Annotated[UUID, Field(strict=False)]


class Message(Payload):
    content: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
    bot_ids: Annotated[list[BotId], Field(max_length=4)] = Field(default_factory=list)
    bot_id: BotId | None = None
    attachment_ids: Annotated[
        list[BotId], Field(max_length=attachments.MAX_PER_MESSAGE)
    ] = Field(default_factory=list)
    plugins: Annotated[list[str], Field(max_length=3)] = Field(default_factory=list)
    # Modo agente: o bot pode usar o próprio navegador sozinho. Ligado por padrão: todo bot é agente.
    agent: bool = True
    thinking: bool = False
    search_web: bool = False
    deep_research: bool = False
    # De onde veio o texto: "voice" quando a pessoa gravou uma mensagem de voz.
    source: Literal["voice"] | None = None
    edit_id: Annotated[int, Field(gt=0)] | None = None
    web_search_offer: Annotated[int, Field(gt=0)] | None = None


class AgentCommand(Payload):
    command: Literal["pause", "resume", "stop"]


class Bot(BotProfile):
    id: UUID
    instructions: Annotated[str, AfterValidator(bot_skills.plain)]
    skills: list[str] = Field(default_factory=list)
    autonomy: Level = "ask"
    computer_enabled: bool = False
    # No perfil o nível fica fora do prompt; na API ele aparece.
    model_tier: ModelTier = "auto"
    color: BotColor = "pearl"
    shape: BotShape = "round"
    pinned: bool = False
    default_plugins: list[str] = Field(default_factory=list)


class BotSummary(Bot):
    last_message: str | None = None
    last_at: datetime | None = None
    working: bool = False
    needs_you: bool = False
    # Alerta urgente aberto, ou o agente parou pedindo ajuda ou com erro: carinha de espanto.
    alarmed: bool = False
    # Tem vigia ligado: o bichinho fica de olho em vez de dormir.
    watching: bool = False
    unread: int = 0
    # O WhatsApp deste bot está conectado agora.
    whatsapp: bool = False


class ReadInput(Payload):
    bot_id: BotId | None = None


class Decision(Payload):
    decision: Literal["approve", "reject"]
    # Máquina dev: subir para a branch base ou só enviar a branch do bot.
    option: Literal["base", "branch"] = "base"
    # Aprovação de ferramenta: só esta vez, nesta conversa, sempre para este agente ou só para este contato.
    scope: Literal["once", "conversation", "bot", "recipient"] = "once"
    # Chave de um servidor MCP, digitada no cartão.
    token: Annotated[SecretStr | None, AfterValidator(mcp.clean_token)] = Field(default=None, max_length=4096)


class RoutineInput(Payload):
    bot_id: BotId | None = None
    action: RoutineAction
    interval_minutes: Annotated[int, Field(ge=1, le=10080)]
    # Conferência do computador: um app (whatsapp, gmail...) ou o endereço HTTPS de um site.
    target: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None
    # Rotina do bot (run_goal): o que fazer em cada execução e, se diária, o horário "HH:MM".
    goal: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None
    at: Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")] | None = None


class WatchInput(Payload):
    bot_id: BotId
    source: Literal["leads", "campaign", "inbox"]
    what: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    urgent_when: Annotated[str, StringConstraints(strip_whitespace=True, max_length=600)] = ""
    interval_minutes: Annotated[int, Field(ge=1, le=1440)] = 5


class RoutineToggle(Payload):
    active: bool


class WatchChange(Payload):
    active: bool | None = None
    urgent_when: Annotated[str, StringConstraints(strip_whitespace=True, max_length=600)] | None = None
    interval_minutes: Annotated[int, Field(ge=1, le=1440)] | None = None


class AlertDecision(Payload):
    status: Literal["resolved", "dismissed", "urgent"]


class HookEvent(BaseModel):
    """Aviso que um sistema de fora manda para o vigia (formato livre e tolerante)."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)
    id: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None
    sender: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = Field(
        "", alias="from"
    )
    subject: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=8000)] = ""


BOT_COLUMNS = (
    "id, name, instructions, focus, tone, color, shape, model_tier, default_plugins, skills, "
    "autonomy, computer_enabled, pinned_at IS NOT NULL AS pinned"
)
MAX_PINNED = 3


def _with_bot_systems(
    conn: Connection, bot_id: UUID, user_id: UUID, profile: BotProfile,
) -> BotProfile:
    """Acrescenta os sistemas cadastrados do bot ao contexto dele (só em memória)."""
    return profile.model_copy(update={
        "instructions": desktop.augment_instructions(conn, bot_id, user_id, profile.instructions)})


@dataclass(frozen=True)
class User:
    id: UUID
    company_id: UUID
    email: str
    name: str
    company: str
    role: Role
    allow_external_ai: bool
    platform_admin: bool = False
    impersonated_by: str | None = None
    # Entrou com senha temporária: precisa criar a própria antes de usar o app.
    must_change_password: bool = False
    # Contexto efetivo: empresa-casa do usuário e, no acesso de super admin, a empresa ativa.
    home_company_id: UUID | None = None
    active_company_id: UUID | None = None
    company_access: bool = False
    # Montou a equipe pronta: o app abre no painel Hoje.
    has_team: bool = False
    # Teste e pagamento (trial.py). closed: modo leitura.
    plan_status: str = "active"
    trial_ends_at: datetime | None = None
    payment_link: str = ""
    closed: bool = False
    # Com um espaço de trabalho aberto, id é o dono do espaço e person_id é a pessoa (spaces.py).
    person_id: UUID | None = None
    space: dict | None = None


def db_session() -> Iterator[Connection]:
    with connect() as conn:
        yield conn


DB = Annotated[Connection, Depends(db_session)]
SessionToken = Annotated[str | None, Cookie(alias=SESSION_COOKIE)]
AdminSessionToken = Annotated[str | None, Cookie(alias=ADMIN_SESSION_COOKIE)]


def session_user(conn: Connection, dot_session: str | None) -> User:
    """Dono da sessão, sem a trava da senha temporária. Use require_user."""
    if not dot_session:
        raise HTTPException(401, "Entre para acessar o Dot.")
    row = conn.execute(
        """SELECT u.id,
                  CASE WHEN s.active_company_id IS NOT NULL THEN i.company_id ELSE u.company_id END
                      AS home_company_id,
                  s.active_company_id,
                  COALESCE(ac.id, u.company_id) AS company_id,
                  u.email, u.name,
                  CASE WHEN s.active_company_id IS NOT NULL THEN 'admin' ELSE u.role END AS role,
                  COALESCE(ac.name, c.name) AS company,
                  COALESCE(ac.allow_external_ai, c.allow_external_ai) AS allow_external_ai,
                  u.platform_admin,
                  CASE WHEN s.active_company_id IS NULL AND s.impersonator_id IS NOT NULL
                            AND s.impersonator_id <> u.id
                       THEN i.name END AS impersonated_by,
                  (s.active_company_id IS NOT NULL) AS company_access,
                  u.must_change_password AND s.impersonator_id IS NULL AS must_change_password,
                  EXISTS (SELECT 1 FROM product_events e WHERE e.user_id = u.id AND e.type = 'team_hatched') AS has_team,
                  t.plan_status, t.trial_ends_at, company_closed(t.plan_status, t.trial_ends_at) AS closed,
                  CASE WHEN s.active_company_id IS NOT NULL OR u.role = 'admin' THEN t.payment_link ELSE '' END AS payment_link,
                  u.last_seen_at IS NULL OR u.last_seen_at < now() - interval '5 minutes'
                      AS stale
           FROM sessions s JOIN users u ON u.id = s.user_id
           JOIN companies c ON c.id = u.company_id
           LEFT JOIN companies ac ON ac.id = s.active_company_id
           JOIN companies t ON t.id = COALESCE(ac.id, u.company_id)
           LEFT JOIN users i ON i.id = s.impersonator_id
           WHERE s.token_hash = %s AND s.expires_at > clock_timestamp()
             AND u.disabled_at IS NULL
             AND (NOT COALESCE(ac.is_demo, c.is_demo) OR %s OR s.active_company_id IS NOT NULL)
             AND ((s.active_company_id IS NULL AND (c.suspended_at IS NULL OR u.platform_admin))
                  OR (s.active_company_id IS NOT NULL AND ac.suspended_at IS NULL))
             AND (s.impersonator_id IS NULL OR i.platform_admin)""",
        (token_hash(dot_session), demo_mode()),
    ).fetchone()
    if row and row.pop("stale") and not row["impersonated_by"]:
        conn.execute("UPDATE users SET last_seen_at = now() WHERE id = %s", (row["id"],))
    user = spaces.enter(conn, User(**row), token_hash(dot_session)) if row else None
    conn.commit()
    if user is None:
        raise HTTPException(401, "Entre para acessar o Dot.")
    return user


# Com senha temporária, só dá para ver o próprio perfil e trocar a senha.
PASSWORD_CHANGE_PATHS = {"/api/me", "/api/me/password"}
PASSWORD_REQUIRED = "Crie a sua senha para continuar."


def require_user(conn: Connection, dot_session: str | None) -> User:
    """Dono da sessão, já com a senha definitiva. Toda autenticação passa por aqui (HTTP,
    WebSocket, eventos); só o perfil e a troca de senha aceitam a senha temporária."""
    user = session_user(conn, dot_session)
    if user.must_change_password:
        raise HTTPException(403, PASSWORD_REQUIRED)
    return user


def require_ready_user(request: Request, conn: DB, dot_session: SessionToken = None) -> User:
    if request.url.path in PASSWORD_CHANGE_PATHS:
        return spaces.scoped(session_user(conn, dot_session), request)
    return spaces.scoped(require_user(conn, dot_session), request)


CurrentUser = Annotated[User, Depends(require_ready_user)]


def require_admin(user: CurrentUser) -> User:
    if user.role != "admin":
        raise WorkspaceError(403, "Esta ação exige acesso de administrador.")
    return user


WorkspaceAdmin = Annotated[User, Depends(require_admin)]


def require_platform_admin(user: CurrentUser) -> User:
    if not user.platform_admin:
        raise HTTPException(403, "Esta área é só para quem administra a plataforma.")
    return user


PlatformAdmin = Annotated[User, Depends(require_platform_admin)]


@router.get("/auth/config")
def public_config(request: Request, conn: DB) -> dict[str, bool]:
    # Só o app lê (header interno): scanner/curl nem sabe que o endpoint existe.
    if request.headers.get("x-dot-request") != "1":
        raise HTTPException(404, "Não encontrado.")
    return {
        "demo": demo_mode(),
        "registration": registration_enabled(),
        "local_registration": local_registration_available(conn, request.url.hostname),
        "signup_requests": signups.requests_enabled(),
    }


def client_ip(request: Request) -> str:
    source = request.headers.get("x-dot-client-ip") or (
        request.client.host if request.client else ""
    )
    try:
        return str(ip_address(source))
    except ValueError:
        return "unknown"


@router.post("/auth/registration/access", status_code=202)
def request_access(
    payload: signups.SignupRequest, request: Request, conn: DB, background: BackgroundTasks
) -> Response:
    if not signups.requests_enabled():
        raise WorkspaceError(404, "Pedidos de cadastro fechados no momento.")
    try:
        newly_created = signups.submit(conn, payload, client_ip(request))
    except signups.SignupError as exc:
        raise WorkspaceError(exc.status, exc.detail) from exc
    if newly_created:
        mail = signups.welcome_mail()
        if mail is not None:
            conn.commit()
            background.add_task(signups.send_received, mail, payload.email, payload.name)
    return Response(status_code=202)


@router.post("/auth/password/reset/request", status_code=202)
def request_password_reset(
    payload: password_recovery.ResetRequest, request: Request, conn: DB,
    background: BackgroundTasks,
) -> Response:
    try:
        settings = mail_settings()
    except (KeyError, ValueError) as exc:
        raise WorkspaceError(503, "Recuperação de senha indisponível no momento.") from exc
    token = password_recovery.request(conn, payload, client_ip(request))
    if token is not None:
        conn.commit()
        background.add_task(password_recovery.send_reset, settings, payload.email, token)
    return Response(status_code=202)


@router.post("/auth/password/reset/accept", status_code=204)
def accept_password_reset(payload: password_recovery.ResetAcceptance, conn: DB) -> Response:
    password_recovery.accept(conn, payload)
    return Response(status_code=204)


@router.post("/auth/registration/local", status_code=201)
def register_locally(
    payload: LocalRegistration, request: Request, response: Response, conn: DB,
    dot_session: SessionToken = None,
) -> User:
    complete_local_registration(conn, payload, request.url.hostname)
    return login(Login(email=payload.email, password=payload.password), response, conn, dot_session)


@router.post("/auth/registration/request", status_code=202)
def start_registration(
    payload: RegistrationRequest, request: Request, conn: DB, background: BackgroundTasks
) -> Response:
    settings = registration_settings()
    token = request_registration(conn, payload, client_ip(request))
    if token is not None:
        background.add_task(send_registration_email, settings, payload.email, token)
    return Response(status_code=202)


@router.post("/auth/registration/accept", status_code=201)
def accept_registration(
    payload: RegistrationAcceptance, response: Response, conn: DB, dot_session: SessionToken = None
) -> User:
    if not registration_enabled():
        raise WorkspaceError(404, "Cadastro de empresas por convite.")
    email = complete_registration(conn, payload)
    return login(Login(email=email, password=payload.password), response, conn, dot_session)


@router.post("/auth/invitations/preview")
def preview_workspace_invite(payload: InviteToken, conn: DB) -> InvitePreview:
    return InvitePreview(**find_invite(conn, payload.token))


@router.post("/auth/invitations/accept", status_code=201)
def accept_workspace_invite(
    payload: InviteAcceptance, response: Response, conn: DB, dot_session: SessionToken = None
) -> User:
    email, company_id = accept_invite(conn, payload)
    return login(
        Login(email=email, password=payload.password, company_id=company_id),
        response, conn, dot_session,
    )


@router.get("/workspace")
def workspace(conn: DB, user: WorkspaceAdmin) -> dict:
    overview = workspace_overview(conn, user.company_id)
    # O registro tem e-mails e códigos internos: é ferramenta de quem opera o ZaiZai.
    return overview if user.platform_admin else {**overview, "audit": []}


@router.post("/workspace/invitations", status_code=201)
def invite_member(payload: InviteInput, conn: DB, user: WorkspaceAdmin) -> NewInvite:
    with conn.transaction():
        lock_workspace_admin(conn, user.company_id, user.id)
        created = issue_invite(conn, user.company_id, user.id, payload)
        company = conn.execute(
            "SELECT name FROM companies WHERE id = %s", (user.company_id,)
        ).fetchone()
    conn.commit()  # O link precisa estar disponível antes de enviar o convite.
    mail = signups.welcome_mail()
    if mail is None or company is None:
        return created
    link = f"{mail.public_url}/#convite={created.token}"
    try:
        emailed = signups.send_member_invite(
            mail, payload.email, company["name"], payload.role, link
        )
    except (ValueError, HeaderParseError) as exc:
        logger.warning("Convite criado, mas o e-mail não pôde ser montado: %s", type(exc).__name__)
        emailed = False
    return created.model_copy(update={"emailed": emailed})


@router.post("/workspace/invitations/{invite_id}/revoke", status_code=204)
def remove_invitation(invite_id: UUID, conn: DB, user: WorkspaceAdmin) -> Response:
    revoke_invite(conn, user.company_id, user.id, invite_id)
    return Response(status_code=204)


@router.post("/workspace/members/{member_id}/access", status_code=204)
def member_access(
    member_id: UUID, payload: AccessInput, conn: DB, user: WorkspaceAdmin
) -> Response:
    change_access(conn, user.company_id, user.id, member_id, payload.enabled)
    return Response(status_code=204)


@router.post("/workspace/members/{member_id}/temporary-password")
def member_temporary_password(member_id: UUID, conn: DB, user: WorkspaceAdmin) -> dict:
    password = profile.reset_password(conn, user.company_id, user.id, member_id)
    return {"password": password, "expires_in_hours": profile.TEMP_HOURS}


@router.post("/workspace/ai-policy", status_code=204)
def workspace_ai_policy(payload: PolicyInput, conn: DB, user: WorkspaceAdmin) -> Response:
    change_ai_policy(conn, user.company_id, user.id, payload.allow_external_ai)
    return Response(status_code=204)


def allow_integration(user: User, provider: str) -> None:
    # IA local (Ollama, LM Studio) não manda dados para fora, então vale mesmo com a
    # política de APIs externas desligada.
    if not user.allow_external_ai and provider not in {"mock", "server"} and not is_local(provider):
        raise WorkspaceError(403, "As APIs externas de IA estão desativadas neste workspace.")


@router.get("/integrations")
def integration_status(conn: DB, user: CurrentUser) -> IntegrationStatus:
    saved = load_integration(conn, IntegrationOwner(user.company_id, user.id))
    return saved.public_status() if saved else IntegrationStatus()


@router.post("/integrations")
def change_integration(payload: IntegrationInput, conn: DB, user: CurrentUser) -> IntegrationStatus:
    allow_integration(user, payload.provider)
    return save_integration(conn, IntegrationOwner(user.company_id, user.id), payload)


@router.post("/integrations/test", status_code=204)
def test_integration(payload: IntegrationInput, conn: DB, user: CurrentUser) -> Response:
    allow_integration(user, payload.provider)
    if not user.allow_external_ai and payload.provider == "server" and not server_ai_is_local():
        raise WorkspaceError(403, "Esta empresa usa só o modo de demonstração.")
    owner = IntegrationOwner(user.company_id, user.id)
    with conn.transaction():
        saved = load_integration(conn, owner)
    provider_for_test(payload, saved, owner).decide(
        ChatContext(history=[], recent_checks=[], message="Oi, confirme com uma saudação curta.")
    )
    return Response(status_code=204)


@router.post("/integrations/models")
def integration_models(payload: IntegrationInput, conn: DB, user: CurrentUser) -> list[str]:
    provider = payload.provider
    allow_integration(user, provider)
    if provider == "server" or provider == "mock":
        raise IntegrationInputError("Escolha um provedor com catálogo de modelos.")
    owner = IntegrationOwner(user.company_id, user.id)
    with conn.transaction():
        saved = load_integration(conn, owner)
    if provider == "ollama" or provider == "lmstudio":
        return local_catalog(provider, payload, saved, owner)
    key = requested_key(provider, payload.api_key, saved, owner)
    return list_models(provider, key)


# ---------------------------------------------------------------- plugins pessoais

@router.get("/plugins/google")
def google_status(conn: DB, user: CurrentUser) -> dict:
    return google_plugins.status(conn, user.company_id, user.id)


GOOGLE_CALLBACK_PATH = "/api/plugins/google/callback"
GOOGLE_CALLBACK_COOKIE = "dot_google_callback"
GoogleCallbackToken = Annotated[str | None, Cookie(alias=GOOGLE_CALLBACK_COOKIE)]


class GoogleConnect(Payload):
    # None = conectar/reconectar tudo; um produto = login só daquele serviço.
    product: Literal["gmail", "agenda", "drive", "docs", "sheets", "slides", "tasks"] | None = None
    # Cartão do chat que pediu o serviço: na volta do login, a tarefa continua.
    approval_id: UUID | None = Field(default=None, strict=False)


@router.post("/plugins/google/connect")
def google_connect(
    request: Request, response: Response, payload: GoogleConnect, conn: DB, user: CurrentUser,
) -> dict:
    if not user.allow_external_ai:
        raise HTTPException(403, "As integrações externas estão desligadas nesta empresa.")
    try:
        url = google_plugins.start(conn, user.company_id, user.id, payload.product, payload.approval_id)
        conn.commit()
    except google_plugins.GooglePluginError as exc:
        raise HTTPException(503, str(exc)) from exc
    # O Google volta por uma navegação externa, que não envia a sessão SameSite=Strict.
    response.set_cookie(
        GOOGLE_CALLBACK_COOKIE, request.cookies[SESSION_COOKIE],
        max_age=google_plugins.OAUTH_STATE_SECONDS, path=GOOGLE_CALLBACK_PATH,
        httponly=True, samesite="lax",
        secure=urlsplit(os.getenv("GOOGLE_REDIRECT_URI", "").strip()).scheme == "https",
    )
    return {"url": url}


@router.get("/plugins/google/callback")
def google_callback(
    conn: DB,
    state: Annotated[str, Query(max_length=200)] = "",
    code: Annotated[str, Query(max_length=4096)] = "",
    error: Annotated[str, Query(max_length=100)] = "",
    dot_session: SessionToken = None,
    callback_token: GoogleCallbackToken = None,
) -> RedirectResponse:
    # O motivo volta na URL para a tela explicar o que houve (sem segredos).
    result, reason, back = "failed", "", None
    if error:
        reason = "denied"
    elif not state or not code:
        reason = "expired"
    else:
        try:
            user = require_user(conn, dot_session or callback_token)
        except HTTPException:
            reason = "session"
        else:
            if not user.allow_external_ai:
                reason = "disabled"
            else:
                try:
                    card = google_plugins.finish(conn, user.company_id, user.id, state, code)
                    if card is not None:
                        back = access.connected(conn, IntegrationOwner(user.company_id, user.id), card)
                    result, reason = "connected", ""
                except google_plugins.GooglePluginError as exc:
                    message = str(exc)
                    reason = ("expired" if "expirada" in message else
                              "scopes" if "permissões" in message else "exchange")
                    logger.warning("google callback failed reason=%s", reason)
                except ProviderError:
                    reason = "exchange"
                    logger.warning("google callback failed reason=exchange")
    target = back or f"/?plugins={result}" + (f"&reason={reason}" if reason else "")
    response = RedirectResponse(
        target, status_code=303, headers={"Referrer-Policy": "no-referrer"},
    )
    response.delete_cookie(GOOGLE_CALLBACK_COOKIE, path=GOOGLE_CALLBACK_PATH)
    return response


@router.delete("/plugins/google", status_code=204)
def google_disconnect(conn: DB, user: CurrentUser) -> Response:
    google_plugins.disconnect(conn, user.company_id, user.id)
    return Response(status_code=204)


class GoogleBotPermission(Payload):
    enabled: bool
    product: Literal["gmail", "agenda", "drive", "docs", "sheets", "slides", "tasks"] | None = None


@router.post("/plugins/google/bots/{bot_id}", status_code=204)
def google_bot_permission(
    bot_id: UUID, payload: GoogleBotPermission, conn: DB, user: CurrentUser,
) -> Response:
    if not user.allow_external_ai:
        raise HTTPException(403, "As integrações externas estão desligadas nesta empresa.")
    try:
        google_plugins.grant(conn, user.company_id, user.id, bot_id, payload.enabled, payload.product)
    except google_plugins.GooglePluginError as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(status_code=204)


# ---------------------------------------------------------------- MCP


class BotServers(Payload):
    server_ids: Annotated[list[BotId], Field(max_length=mcp.MAX_SERVERS)]


def mcp_failure(exc: Exception) -> HTTPException:
    if isinstance(exc, LookupError):
        return HTTPException(404, str(exc.args[0]) if exc.args else "Não encontrado.")
    return HTTPException(422, str(exc))


@router.get("/mcp/servers")
def mcp_servers(conn: DB, user: CurrentUser) -> list[dict]:
    with conn.transaction():
        return mcp.listing(conn, IntegrationOwner(user.company_id, user.id))


@router.post("/mcp/servers", status_code=201)
def create_mcp_server(payload: mcp.ServerInput, conn: DB, user: CurrentUser) -> dict:
    try:
        return mcp.save(conn, IntegrationOwner(user.company_id, user.id), payload, user.allow_external_ai)
    except (mcp.McpError, LookupError) as exc:
        raise mcp_failure(exc) from exc


@router.post("/mcp/servers/{server_id}")
def update_mcp_server(server_id: UUID, payload: mcp.ServerInput, conn: DB, user: CurrentUser) -> dict:
    try:
        return mcp.save(
            conn, IntegrationOwner(user.company_id, user.id), payload, user.allow_external_ai, server_id
        )
    except (mcp.McpError, LookupError) as exc:
        raise mcp_failure(exc) from exc


@router.post("/mcp/servers/{server_id}/sync")
def sync_mcp_server(server_id: UUID, conn: DB, user: CurrentUser) -> dict:
    try:
        return mcp.sync(conn, IntegrationOwner(user.company_id, user.id), server_id, user.allow_external_ai)
    except (mcp.McpError, LookupError) as exc:
        raise mcp_failure(exc) from exc


@router.delete("/mcp/servers/{server_id}", status_code=204)
def delete_mcp_server(server_id: UUID, conn: DB, user: CurrentUser) -> Response:
    try:
        mcp.delete(conn, IntegrationOwner(user.company_id, user.id), server_id)
    except LookupError as exc:
        raise mcp_failure(exc) from exc
    return Response(status_code=204)


@router.post("/bots/{bot_id}/mcp")
def set_bot_mcp(bot_id: UUID, payload: BotServers, conn: DB, user: CurrentUser) -> dict:
    try:
        ids = mcp.set_bot_servers(
            conn, IntegrationOwner(user.company_id, user.id), bot_id, payload.server_ids
        )
    except LookupError as exc:
        raise mcp_failure(exc) from exc
    return {"bot_id": str(bot_id), "server_ids": ids}


@router.get("/bots/{bot_id}/machine")
def bot_machine(bot_id: UUID, conn: DB, user: CurrentUser) -> dict:
    owner = IntegrationOwner(user.company_id, user.id)
    with conn.transaction():
        owned_bot(conn, user, bot_id)
        config = workstation.describe(conn, owner, bot_id)
        machine = workstation.load(conn, owner, bot_id)
    return {
        "config": config,
        "status": workstation.status(machine.key if machine else bot_id),
        "configured": workstation.configured(),
        "demo_agent": workstation.demo_agent_allowed(),
    }


@router.post("/bots/{bot_id}/machine")
def save_bot_machine(bot_id: UUID, payload: workstation.MachineInput, conn: DB, user: CurrentUser) -> dict:
    try:
        return workstation.save(
            conn, IntegrationOwner(user.company_id, user.id), bot_id, payload, user.allow_external_ai
        )
    except LookupError as exc:
        raise HTTPException(404, "Bot não encontrado.") from exc
    except workstation.SetupError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("/bots/{bot_id}/machine", status_code=204)
def delete_bot_machine(bot_id: UUID, conn: DB, user: CurrentUser) -> Response:
    """Apaga os arquivos da máquina e esquece repositório e chaves."""
    with conn.transaction():
        owned_bot(conn, user, bot_id)
    try:
        workstation.reset(bot_id)
    except (workstation.Unavailable, workstation.SetupError) as exc:
        raise HTTPException(503, str(exc)) from exc
    workstation.forget(conn, IntegrationOwner(user.company_id, user.id), bot_id)
    return Response(status_code=204)


# ---------------------------------------------------------------- voz


@router.get("/voice")
def voice_config(user: CurrentUser) -> dict:
    return voice.public_config(user.allow_external_ai)


VoiceStyle = Literal["natural", "profissional", "calma", "animada"]


class VoicePrefs(Payload):
    bot_id: BotId | None = None
    voice: Annotated[str, StringConstraints(max_length=64)] = ""
    style: VoiceStyle = "natural"


class VoiceSample(Payload):
    voice: Annotated[str, StringConstraints(max_length=64)] = ""
    style: VoiceStyle = "natural"


def voice_prefs(conn: Connection, user: User, bot_id: UUID | None) -> dict:
    row = conn.execute(
        "SELECT voice, style FROM voice_prefs WHERE user_id = %s AND target = %s",
        (user.id, str(bot_id) if bot_id else "guide"),
    ).fetchone()
    choice = {"voice": row["voice"], "style": row["style"]} if row else {"voice": "", "style": voice.DEFAULT_STYLE}
    if not voice.valid_voice(choice["voice"]):
        choice["voice"] = ""  # saiu da lista do servidor: volta para a padrão
    return choice


class BriefingPref(Payload):
    enabled: bool


@router.get("/me/briefing")
def briefing_get(conn: DB, user: CurrentUser) -> dict:
    row = conn.execute(
        "SELECT briefing_enabled FROM users WHERE id = %s", (user.id,)).fetchone()
    return {"enabled": bool(row and row["briefing_enabled"])}


@router.put("/me/briefing")
def briefing_put(payload: BriefingPref, conn: DB, user: CurrentUser) -> dict:
    with conn.transaction():
        conn.execute(
            "UPDATE users SET briefing_enabled = %s WHERE id = %s",
            (payload.enabled, user.id))
    return {"enabled": payload.enabled}


@router.get("/voice/prefs")
def get_voice_prefs(conn: DB, user: CurrentUser, bot_id: UUID | None = None) -> dict:
    with conn.transaction():
        if bot_id is not None:
            owned_bot(conn, user, bot_id)
        return voice_prefs(conn, user, bot_id)


@router.post("/voice/prefs")
def save_voice_prefs(payload: VoicePrefs, conn: DB, user: CurrentUser) -> dict:
    if not voice.valid_voice(payload.voice):
        raise HTTPException(422, "Essa voz não está na lista do servidor.")
    with conn.transaction():
        if payload.bot_id is not None:
            owned_bot(conn, user, payload.bot_id)
        conn.execute(
            """INSERT INTO voice_prefs (user_id, target, voice, style) VALUES (%s, %s, %s, %s)
               ON CONFLICT (user_id, target) DO UPDATE
               SET voice = EXCLUDED.voice, style = EXCLUDED.style, updated_at = now()""",
            (user.id, str(payload.bot_id) if payload.bot_id else "guide", payload.voice, payload.style),
        )
    return {"voice": payload.voice, "style": payload.style}


@router.post("/voice/preview")
async def voice_preview(payload: VoiceSample, user: CurrentUser) -> Response:
    """Uma frase de amostra na voz escolhida, para a pessoa ouvir antes de ligar."""
    reason = voice.unavailable_reason(user.allow_external_ai)
    if reason:
        raise HTTPException(403 if "administrador" in reason else 503, reason)
    if not voice.valid_voice(payload.voice):
        raise HTTPException(422, "Essa voz não está na lista do servidor.")
    try:
        plan, _ = await asyncio.to_thread(voice_admission, user, None)
    except credits.LimitReached as exc:
        raise HTTPException(402, str(exc)) from exc
    try:
        audio, spent = await voice.preview(payload.voice, payload.style)
    except voice.VoiceError as exc:
        await asyncio.to_thread(voice_charge, user, None, plan, [voice.Usage().event(599)])
        raise HTTPException(502, str(exc)) from exc
    await asyncio.to_thread(voice_charge, user, None, plan, [spent.event()])
    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})


def voice_admission(user: User, bot_id: UUID | None) -> tuple[credits.Plan, list[str]]:
    """Confere o bot, o saldo e devolve os nomes que a transcrição deve escrever certo."""
    with connect() as conn:
        if bot_id is not None:
            with conn.transaction():
                owned_bot(conn, user, bot_id)
        meter = credits.Meter(conn, user.company_id, user.id, False)
        with conn.transaction():
            plan = meter.plan("avancado")
            names = [row["name"] for row in conn.execute(
                "SELECT name FROM bots WHERE company_id = %s AND user_id = %s", (user.company_id, user.id),
            ).fetchall()]
    return plan, names


def voice_charge(user: User, bot_id: UUID | None, plan: credits.Plan, events: list[usage.UsageEvent]) -> None:
    with connect() as conn:
        with conn.transaction():
            usage.save(conn, user.company_id, user.id, bot_id, events)
        spent = credits.credits_for(plan.tier, events, credits.TYPICAL_VOICE)
        credits.Meter(conn, user.company_id, user.id, False).charge(plan, spent, bot_id, "voice")


@router.post("/voice/transcribe")
async def voice_transcribe(request: Request, user: CurrentUser, bot_id: UUID | None = None) -> dict:
    """Mensagem de voz: recebe PCM16 mono 16 kHz (cru ou WAV) e devolve o texto. O áudio não fica salvo."""
    reason = voice.unavailable_reason(user.allow_external_ai)
    if reason:
        raise HTTPException(403 if "administrador" in reason else 503, reason)
    limit = voice.max_upload_bytes()
    if int(request.headers.get("content-length") or 0) > limit:
        raise HTTPException(413, f"O áudio passou de {voice.max_seconds()} segundos.")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise HTTPException(413, f"O áudio passou de {voice.max_seconds()} segundos.")
    try:
        pcm = voice.read_audio(bytes(body), request.headers.get("content-type") or "")
    except voice.VoiceError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        plan, names = await asyncio.to_thread(voice_admission, user, bot_id)
    except credits.LimitReached as exc:
        raise HTTPException(402, str(exc)) from exc
    try:
        transcript = await voice.transcribe(pcm, names)
    except voice.VoiceError as exc:
        await asyncio.to_thread(voice_charge, user, bot_id, plan, [voice.Usage().event(599)])
        raise HTTPException(502, str(exc)) from exc
    await asyncio.to_thread(voice_charge, user, bot_id, plan, [transcript.usage.event()])
    return {"text": transcript.text, "seconds": round(len(pcm) / voice.BYTES_PER_SECOND, 1)}


@router.get("/health")
def health(conn: DB) -> dict[str, str]:
    conn.execute("SELECT 1")
    return {"status": "ok"}


def _login_candidates(conn: Connection, payload: Login) -> list[dict]:
    """Contas (uma por empresa) cujo e-mail e senha batem, já sem senha expirada/suspensa."""
    rows = conn.execute(
        """SELECT u.id, u.company_id, u.email, u.name, u.role, u.password_hash, c.name AS company,
                  c.allow_external_ai, u.platform_admin, c.suspended_at IS NOT NULL AS suspended,
                  u.must_change_password,
                  coalesce(u.password_expires_at <= clock_timestamp(), false) AS password_expired
           FROM users u JOIN companies c ON c.id = u.company_id
           WHERE u.email = %s AND u.disabled_at IS NULL AND (NOT c.is_demo OR %s)
             AND (%s::uuid IS NULL OR u.company_id = %s)
           ORDER BY u.platform_admin DESC, u.created_at ASC""",
        (payload.email.lower(), demo_mode(), payload.company_id, payload.company_id),
    ).fetchall()
    matched = []
    expired = False
    suspended_seen = False
    for raw in rows:
        row = dict(raw)
        if not verify_password(payload.password, row.pop("password_hash")):
            continue
        is_expired = row.pop("password_expired")
        suspended = row.pop("suspended")
        if is_expired:
            expired = True
            continue
        if suspended and not row["platform_admin"]:
            suspended_seen = True
            continue
        matched.append(row)
    if matched:
        return matched
    if suspended_seen:
        return [{"_suspended": True}]
    return [{"_expired": True}] if expired else []


_login_failures: dict[str, tuple[int, float]] = {}
LOGIN_LIMIT = 10
LOGIN_WINDOW = 300.0


def _login_blocked(key: str) -> bool:
    hit = _login_failures.get(key)
    if hit is None:
        return False
    count, since = hit
    if time.monotonic() - since > LOGIN_WINDOW:
        _login_failures.pop(key, None)
        return False
    return count >= LOGIN_LIMIT


def _login_failed(key: str) -> None:
    now = time.monotonic()
    count, since = _login_failures.get(key, (0, now))
    if now - since > LOGIN_WINDOW:
        count, since = 0, now
    _login_failures[key] = (count + 1, since)


@router.post("/login")
def login(
    payload: Login, response: Response, conn: DB,
    dot_session: SessionToken = None, request: Request = None,  # type: ignore[assignment]
) -> User:
    # request no fim (anotação pura p/ o FastAPI injetar; default p/ chamadas internas).
    attempt_key = f"{payload.email.lower()}|{client_ip(request) if request is not None else 'internal'}"
    if _login_blocked(attempt_key):
        raise HTTPException(
            429, "Muitas tentativas de login. Aguarde alguns minutos e tente de novo.")
    candidates = _login_candidates(conn, payload)
    if not candidates:
        _login_failed(attempt_key)
        if payload.company_id is not None:
            probe = _login_candidates(
                conn, payload.model_copy(update={"company_id": None}))
            if any(not c.get("_expired") and not c.get("_suspended") for c in probe):
                raise HTTPException(
                    401, "A senha desta empresa é outra. Cada empresa tem a sua senha — "
                         "confira a senha usada nela ou recupere o acesso.")
        raise HTTPException(401, "E-mail ou senha inválidos.")
    if candidates[0].get("_expired"):
        _login_failed(attempt_key)
        raise HTTPException(
            401, "Essa senha temporária expirou. Peça uma nova ao administrador do workspace."
        )
    if candidates[0].get("_suspended"):
        raise HTTPException(
            403, "O acesso desta empresa está suspenso. Fale com o suporte do ZaiZai."
        )
    if payload.company_id is None and len(candidates) > 1:
        raise HTTPException(409, detail={
            "code": "company_choice",
            "companies": [
                {
                    "company_id": str(row["company_id"]), "name": row["company"],
                    "role": row["role"],
                }
                for row in candidates
            ],
        })
    row = candidates[0]
    _login_failures.pop(attempt_key, None)
    if dot_session:
        conn.execute("DELETE FROM sessions WHERE token_hash = %s", (token_hash(dot_session),))
    # Sem limpeza de expiradas aqui: além de disputar travas com o worker, o
    # SET LOCAL do prune vazava pelo savepoint e derrubava o login em 3s de lock.
    # A limpeza global roda só no worker (jobs.prune_all_sessions), com índice.
    conn.execute("UPDATE users SET last_seen_at = now() WHERE id = %s", (row["id"],))
    token = secrets.token_urlsafe(32)
    conn.execute(
        """INSERT INTO sessions (token_hash, user_id, expires_at)
           VALUES (%s, %s, clock_timestamp() + %s * interval '1 second')""",
        (token_hash(token), row["id"], SESSION_SECONDS),
    )
    conn.commit()
    sessions.set_cookie(response, token)
    # Sobra de um "entrar como" anterior neste navegador não pode voltar por cima deste login.
    response.delete_cookie(ADMIN_SESSION_COOKIE)
    return session_user(conn, token)


@router.get("/me")
def me(response: Response, conn: DB, dot_session: SessionToken = None,
       dot_admin_session: AdminSessionToken = None) -> User:
    """Quem está usando. É a primeira chamada do app, então também renova a sessão."""
    token = dot_session
    try:
        user = session_user(conn, token)
    except HTTPException:
        # O acesso de 1 h a outra empresa venceu: volta para o login do super admin,
        # que continua valendo, em vez de pedir a senha de novo.
        if not dot_admin_session:
            raise
        token = dot_admin_session
        user = session_user(conn, token)
        response.delete_cookie(ADMIN_SESSION_COOKIE)
    if token and sessions.renew(conn, token_hash(token)):
        sessions.set_cookie(response, token)
    return user


@router.get("/me/companies")
def my_companies(conn: DB, user: CurrentUser) -> dict:
    """Empresas que a pessoa pode abrir: as dela (mesmo e-mail) e, para super admin, todas."""
    with conn.transaction():
        rows = conn.execute(
            """SELECT c.id AS company_id, c.name, c.suspended_at IS NOT NULL AS suspended,
                      u.id AS user_id, u.role
               FROM companies c
               LEFT JOIN users u ON u.company_id = c.id AND u.email = %s AND u.disabled_at IS NULL
               WHERE u.id IS NOT NULL OR %s
               ORDER BY c.name""",
            (user.email, user.platform_admin),
        ).fetchall()
    companies = []
    seen = set()
    for row in rows:
        if row["company_id"] in seen:
            continue
        seen.add(row["company_id"])
        if row["suspended"] and not user.platform_admin:
            continue
        companies.append({
            "company_id": str(row["company_id"]), "name": row["name"],
            "role": row["role"], "user_id": str(row["user_id"]) if row["user_id"] else None,
            "suspended": bool(row["suspended"]),
            "via_platform": row["user_id"] is None,
        })
    return {"companies": companies, "platform_admin": user.platform_admin}


class SwitchCompanyInput(Payload):
    company_id: BotId


@router.post("/me/switch-company")
def switch_company(
    payload: SwitchCompanyInput, conn: DB, user: CurrentUser, dot_session: SessionToken = None,
) -> User:
    """Troca a sessão para outra empresa da própria pessoa (mesmo e-mail), sem nova senha.

    De uma sessão de acesso via Plataforma (shadow) também vale — mas só para
    empresa em que a pessoa tem conta própria: o shadow encerra e a sessão
    passa a ser a da conta escolhida.
    """
    if not dot_session or user.impersonated_by:
        raise HTTPException(409, "Saia do acesso atual antes de trocar de empresa.")
    with conn.transaction():
        target = conn.execute(
            """SELECT u.id FROM users u JOIN companies c ON c.id = u.company_id
               WHERE u.email = %s AND u.company_id = %s AND u.disabled_at IS NULL
                 AND c.suspended_at IS NULL""",
            (user.email, payload.company_id),
        ).fetchone()
        if target is None:
            raise HTTPException(404, "Empresa não encontrada para este usuário.")
        changed = conn.execute(
            """UPDATE sessions SET user_id = %s, active_company_id = NULL, active_space_id = NULL
               WHERE token_hash = %s AND user_id = %s RETURNING token_hash""",
            (target["id"], token_hash(dot_session), user.person_id or user.id),
        ).fetchone()
        if changed is None:
            raise HTTPException(409, "Sessão atual não permite trocar de empresa.")
    conn.commit()
    return session_user(conn, dot_session)


def not_impersonating(user: User) -> None:
    if user.impersonated_by:
        raise HTTPException(403, "No modo suporte não dá para mudar o perfil de outra pessoa.")


@router.post("/me/profile")
def update_profile(payload: profile.ProfileInput, conn: DB, user: CurrentUser) -> User:
    not_impersonating(user)
    with conn.transaction():
        profile.change_name(conn, user.person_id or user.id, payload.name)
    return replace(user, name=payload.name)


@router.post("/me/password", status_code=204)
def update_password(
    payload: profile.PasswordInput, conn: DB, user: CurrentUser, dot_session: SessionToken = None
) -> Response:
    not_impersonating(user)
    assert dot_session
    with conn.transaction():
        profile.change_password(
            conn, user.id, payload.current_password, payload.new_password, token_hash(dot_session)
        )
    return Response(status_code=204)


@router.post("/logout", status_code=204)
def logout(conn: DB, dot_session: SessionToken = None, device: push.Device | None = None,
           dot_admin_session: AdminSessionToken = None) -> Response:
    if dot_session:
        if device and device.endpoint:
            conn.execute(
                """DELETE FROM push_subscriptions p USING sessions s
                   WHERE p.endpoint = %s AND s.token_hash = %s AND p.user_id = s.user_id""",
                (device.endpoint, token_hash(dot_session)),
            )
    # Sair encerra as duas: a do super admin guardada não pode sobrar valendo no servidor.
    conn.execute("DELETE FROM sessions WHERE token_hash = ANY(%s)",
                 ([token_hash(token) for token in (dot_session, dot_admin_session) if token],))
    conn.commit()
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE)
    response.delete_cookie(ADMIN_SESSION_COOKIE)
    return response


def conversation_for(conn: Connection, user: User, bot_id: UUID | None = None) -> UUID:
    owner = (user.company_id, user.id)
    if bot_id is None:
        conn.execute(
            """INSERT INTO conversations (company_id, user_id) VALUES (%s, %s)
               ON CONFLICT (company_id, user_id) WHERE bot_id IS NULL DO NOTHING""",
            owner,
        )
    else:
        conn.execute(
            """INSERT INTO conversations (company_id, user_id, bot_id) VALUES (%s, %s, %s)
               ON CONFLICT (company_id, user_id, bot_id) WHERE bot_id IS NOT NULL DO NOTHING""",
            (*owner, bot_id),
        )
    row = conn.execute(
        """SELECT id FROM conversations WHERE company_id = %s AND user_id = %s
           AND bot_id IS NOT DISTINCT FROM %s""",
        (*owner, bot_id),
    ).fetchone()
    assert row is not None
    return row["id"]


@router.get("/bots")
def list_bots(conn: DB, user: CurrentUser) -> list[BotSummary]:
    rows = conn.execute(
        """SELECT b.id, b.name, b.instructions, b.focus, b.tone, b.color, b.shape, b.model_tier,
                   b.default_plugins, b.skills, b.autonomy, b.computer_enabled,
                   b.pinned_at IS NOT NULL AS pinned,
                  last.content AS last_message, last.created_at AS last_at,
                  COALESCE(c.busy_since > clock_timestamp() - interval '5 minutes', false)
                      AS working,
                  COALESCE(EXISTS (
                      SELECT 1 FROM approvals a
                      WHERE a.conversation_id = c.id AND a.status = 'pending'
                        AND a.message_id > c.cleared_through_message_id
                  ) OR EXISTS (
                      SELECT 1 FROM proposals p LEFT JOIN tasks t ON t.proposal_id = p.id
                      WHERE p.conversation_id = c.id AND t.id IS NULL
                          AND p.message_id > c.cleared_through_message_id
                          AND p.run_at > clock_timestamp() AND p.dismissed_at IS NULL
                  ), false) AS needs_you,
                  COALESCE(EXISTS (
                      SELECT 1 FROM watch_events e JOIN watches w ON w.id = e.watch_id
                      WHERE w.conversation_id = c.id AND e.status = 'urgent'
                  ) OR last.kind = 'browse' AND last.payload->>'status' IN ('ask', 'error'),
                  false) AS alarmed,
                  COALESCE(EXISTS (
                      SELECT 1 FROM watches w WHERE w.conversation_id = c.id AND w.active
                  ), false) AS watching,
                  (SELECT count(*) FROM messages m
                   WHERE m.conversation_id = c.id AND m.role = 'assistant'
                       AND m.kind <> 'status' AND m.id > GREATEST(c.read_message_id, c.cleared_through_message_id)) AS unread,
                  EXISTS (SELECT 1 FROM bot_connections k WHERE k.bot_id = b.id AND k.app = 'whatsapp'
                          AND k.status = 'connected') AS whatsapp
           FROM bots b
           LEFT JOIN conversations c ON c.bot_id = b.id
               AND c.company_id = b.company_id AND c.user_id = b.user_id
           LEFT JOIN LATERAL (
               SELECT m.content, m.created_at, m.kind, m.payload FROM messages m
               WHERE m.conversation_id = c.id AND m.id > c.cleared_through_message_id
               ORDER BY m.id DESC LIMIT 1
           ) last ON true
           WHERE b.company_id = %s AND b.user_id = %s
           ORDER BY b.pinned_at NULLS LAST, b.created_at, b.id""",
        (user.company_id, user.id),
    ).fetchall()
    return [BotSummary(**row) for row in rows]


def insert_bot(payload: BotInput, conn: Connection, user: User) -> Bot:
    if payload.name.casefold() == HANNI_NAME.casefold():
        raise HTTPException(409, "Este nome é reservado para o bot principal.")
    limits = enterprise.company_limits(conn, user.company_id)
    existing = conn.execute(
        "SELECT count(*) AS n FROM bots WHERE company_id = %s", (user.company_id,),
    ).fetchone()["n"]
    if existing >= limits["bots"]:
        raise HTTPException(
            403,
            f"Limite de {limits['bots']} bots do plano {limits['label']} atingido. "
            "Peça bots extras ao administrador da plataforma.",
        )
    row = conn.execute(
        f"""INSERT INTO bots
                   (company_id, user_id, name, instructions, focus, tone, color, shape, model_tier, default_plugins, skills)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING
               RETURNING {BOT_COLUMNS}""",
        (
            user.company_id,
            user.id,
            payload.name,
            bot_skills.stored_instructions(
                payload.name, payload.instructions, payload.focus,
                explicit_ids=list(payload.skills) if payload.skills else None,
            ),
            payload.focus,
            payload.tone,
            payload.color,
            payload.shape,
            payload.model_tier,
            payload.default_plugins,
            list(payload.skills),
        ),
    ).fetchone()
    if row is None:
        raise HTTPException(409, "Já existe um bot com esse nome.")
    return Bot(**row)


@router.post("/bots", status_code=201)
def create_bot(payload: BotInput, conn: DB, user: CurrentUser, greet: bool = False) -> Bot:
    with conn.transaction():
        return first_steps.greet(conn, insert_bot(payload, conn, user)) if greet else insert_bot(payload, conn, user)


@router.post("/bot-suggestions/{message_id}/create", status_code=201)
def create_suggested_bot(
    message_id: Annotated[int, Path(gt=0, lt=2**63)], payload: BotInput, conn: DB, user: CurrentUser
) -> Bot:
    with conn.transaction():
        message = conn.execute(
            """SELECT m.payload->>'created_bot_id' AS created_bot_id, m.conversation_id
               FROM messages m JOIN conversations c ON c.id = m.conversation_id
               WHERE m.id = %s AND m.kind = 'bot_suggestion' AND c.bot_id IS NULL
                   AND m.id > c.cleared_through_message_id
                   AND c.company_id = %s AND c.user_id = %s FOR UPDATE OF m""",
            (message_id, user.company_id, user.id),
        ).fetchone()
        if not message:
            raise HTTPException(404, "Sugestão não encontrada.")
        if message["created_bot_id"]:
            row = conn.execute(
                f"""SELECT {BOT_COLUMNS} FROM bots
                    WHERE id = %s AND company_id = %s AND user_id = %s""",
                (message["created_bot_id"], user.company_id, user.id),
            ).fetchone()
            if not row:
                raise HTTPException(409, "Esta sugestão já foi usada.")
            return Bot(**row)
        bot = first_steps.greet(conn, insert_bot(payload, conn, user))
        conn.execute(
            """UPDATE messages SET payload = jsonb_set(payload, '{created_bot_id}', to_jsonb(%s::text))
               WHERE id = %s""",
            (str(bot.id), message_id),
        )
        post(
            conn,
            message["conversation_id"],
            f"{bot.name} foi criado e já está disponível.",
            HANNI_NAME,
            payload={"suggestions": bot_skills.next_steps(
                payload.name, payload.instructions, payload.focus,
            )},
        )
        return bot


class TierChoice(Payload):
    tier: ModelTier


@router.get("/guide/tier")
def guide_tier(conn: DB, user: CurrentUser) -> dict:
    row = conn.execute("SELECT guide_tier FROM users WHERE id = %s", (user.id,)).fetchone()
    return {"tier": row["guide_tier"] if row else credits.GUIDE_TIER}


@router.post("/guide/tier")
def choose_guide_tier(payload: TierChoice, conn: DB, user: CurrentUser) -> dict:
    """Modelo da ZaiZai, trocado pela própria conversa."""
    with conn.transaction():
        conn.execute("UPDATE users SET guide_tier = %s WHERE id = %s", (payload.tier, user.id))
    return {"tier": payload.tier}


@router.post("/bots/{bot_id}/tier")
def choose_bot_tier(bot_id: UUID, payload: TierChoice, conn: DB, user: CurrentUser) -> Bot:
    """Troca só o modelo do bot, sem mexer no resto do perfil."""
    with conn.transaction():
        row = conn.execute(
            f"""UPDATE bots SET model_tier = %s WHERE id = %s AND company_id = %s AND user_id = %s
               RETURNING {BOT_COLUMNS}""",
            (payload.tier, bot_id, user.company_id, user.id),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Bot não encontrado.")
    return Bot(**row)


class AutonomyChoice(Payload):
    level: Level


@router.post("/bots/{bot_id}/autonomy")
def choose_bot_autonomy(bot_id: UUID, payload: AutonomyChoice, conn: DB, user: CurrentUser) -> Bot:
    """Apenas o dono pode conceder autonomia; templates e IA não alteram este campo."""
    with conn.transaction():
        row = conn.execute(
            f"""UPDATE bots SET autonomy = %s
                WHERE id = %s AND company_id = %s AND user_id = %s
                RETURNING {BOT_COLUMNS}""",
            (payload.level, bot_id, user.company_id, user.id),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Zaibot não encontrado.")
    return Bot(**row)


class ComputerAccessChoice(Payload):
    enabled: bool


@router.post("/bots/{bot_id}/computer-access")
def choose_bot_computer_access(
    bot_id: UUID, payload: ComputerAccessChoice, conn: DB, user: CurrentUser,
) -> Bot:
    """Permissão deste bot para usar o computador pareado (app desktop)."""
    with conn.transaction():
        row = conn.execute(
            f"""UPDATE bots SET computer_enabled = %s
                WHERE id = %s AND company_id = %s AND user_id = %s
                RETURNING {BOT_COLUMNS}""",
            (payload.enabled, bot_id, user.company_id, user.id),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Zaibot não encontrado.")
    return Bot(**row)


class BotSystemInput(Payload):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]


def _system_row(row: dict) -> dict:
    return {
        "id": str(row["id"]), "name": row["name"], "url": row["url"],
        "last_login_at": row["last_login_at"], "created_at": row["created_at"],
    }


@router.get("/bots/{bot_id}/systems")
def list_bot_systems(bot_id: UUID, conn: DB, user: CurrentUser) -> list[dict]:
    owned_bot(conn, user, bot_id)
    return [_system_row(row) for row in desktop.list_systems(conn, bot_id)]


@router.post("/bots/{bot_id}/systems", status_code=201)
def create_bot_system(
    bot_id: UUID, payload: BotSystemInput, conn: DB, user: CurrentUser,
) -> dict:
    owned_bot(conn, user, bot_id)
    try:
        row = desktop.create_system(conn, user, bot_id, payload.name, payload.url)
    except desktop.DeviceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    return _system_row(row)


@router.delete("/bots/{bot_id}/systems/{system_id}", status_code=204)
def delete_bot_system(
    bot_id: UUID, system_id: UUID, conn: DB, user: CurrentUser,
) -> Response:
    owned_bot(conn, user, bot_id)
    if not desktop.delete_system(conn, user, bot_id, system_id):
        raise HTTPException(404, "Sistema não encontrado.")
    return Response(status_code=204)


@router.post("/bots/{bot_id}/systems/{system_id}/open")
def open_bot_system(
    bot_id: UUID, system_id: UUID, conn: DB, user: CurrentUser,
) -> dict:
    """Abre o sistema no navegador local do bot (a pessoa loga lá, visível).

    A senha digitada fica só no perfil do PC — o servidor nunca a vê.
    """
    owned_bot(conn, user, bot_id)
    row = conn.execute(
        """SELECT id, name, url, last_login_at FROM bot_systems
           WHERE id = %s AND bot_id = %s AND company_id = %s AND user_id = %s""",
        (system_id, bot_id, user.company_id, user.id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Sistema não encontrado.")
    machine_id = desktop.machine_for_bot(bot_id)
    if machine_id is None:
        raise HTTPException(
            409, "Abra o app ZaiZai no seu computador para acessar este sistema.")
    try:
        result = desktop.hub.call_sync(
            machine_id, "open_system",
            {"bot_id": str(bot_id), "url": row["url"]}, timeout=30)
    except desktop.DesktopOffline as exc:
        raise HTTPException(409, str(exc)) from exc
    except desktop.DesktopRpcError as exc:
        raise HTTPException(502, str(exc)) from exc
    desktop.mark_system_login(conn, system_id)
    desktop.log_activity(
        conn, user.company_id, user.id, bot_id, machine_id, "system_open",
        f"{row['name']} ({row['url']})", "navegador aberto para login")
    updated = conn.execute(
        "SELECT last_login_at FROM bot_systems WHERE id = %s", (system_id,)).fetchone()
    return {
        "ok": True, "opened_url": (result or {}).get("url") if isinstance(result, dict) else None,
        "last_login_at": updated["last_login_at"] if updated else None,
    }


@router.post("/bots/{bot_id}")
def update_bot(bot_id: UUID, payload: BotInput, conn: DB, user: CurrentUser) -> Bot:
    if payload.name.casefold() == HANNI_NAME.casefold():
        raise HTTPException(409, "Este nome é reservado para o bot principal.")
    try:
        with conn.transaction():
            row = conn.execute(
                f"""UPDATE bots SET name = %s, instructions = %s, focus = %s, tone = %s,
                       color = %s, shape = %s, model_tier = %s,
                       default_plugins = COALESCE(%s, default_plugins),
                       skills = COALESCE(%s, skills)
                   WHERE id = %s AND company_id = %s AND user_id = %s
                   RETURNING {BOT_COLUMNS}""",
                (
                    payload.name,
                    bot_skills.stored_instructions(payload.name, bot_skills.plain(payload.instructions),
                                                   payload.focus, list(payload.skills) or None),
                    payload.focus,
                    payload.tone,
                    payload.color,
                    payload.shape,
                    payload.model_tier,
                    payload.default_plugins if "default_plugins" in payload.model_fields_set else None,
                    list(payload.skills) if "skills" in payload.model_fields_set else None,
                    bot_id,
                    user.company_id,
                    user.id,
                ),
            ).fetchone()
            if row is None:
                raise HTTPException(404, "Bot não encontrado.")
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(409, "Já existe um bot com esse nome.") from exc
    return Bot(**row)


class PinInput(Payload):
    pinned: bool


@router.post("/bots/{bot_id}/pin")
def pin_bot(bot_id: UUID, payload: PinInput, conn: DB, user: CurrentUser) -> dict:
    """Fixa o bot no topo da lista lateral (até MAX_PINNED por usuário)."""
    with conn.transaction():
        # Trava os bots do usuário para o limite valer com cliques simultâneos.
        rows = conn.execute(
            """SELECT id, pinned_at IS NOT NULL AS pinned FROM bots
               WHERE company_id = %s AND user_id = %s FOR UPDATE""",
            (user.company_id, user.id),
        ).fetchall()
        current = next((row for row in rows if row["id"] == bot_id), None)
        if current is None:
            raise HTTPException(404, "Bot não encontrado.")
        if payload.pinned and not current["pinned"]:
            if sum(row["pinned"] for row in rows) >= MAX_PINNED:
                raise HTTPException(409, f"Dá para fixar até {MAX_PINNED} bots. Desafixe um antes.")
            conn.execute("UPDATE bots SET pinned_at = clock_timestamp() WHERE id = %s", (bot_id,))
        elif not payload.pinned:
            conn.execute("UPDATE bots SET pinned_at = NULL WHERE id = %s", (bot_id,))
    return {"id": str(bot_id), "pinned": payload.pinned}


def owned_bot(conn: Connection, user: User, bot_id: UUID) -> None:
    row = conn.execute(
        "SELECT 1 FROM bots WHERE id = %s AND company_id = %s AND user_id = %s",
        (bot_id, user.company_id, user.id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Bot não encontrado.")


@router.post("/bots/{bot_id}/delete", status_code=204)
def delete_bot(bot_id: UUID, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        deleted = conn.execute(
            """DELETE FROM bots WHERE id = %s AND company_id = %s AND user_id = %s
               RETURNING id""",
            (bot_id, user.company_id, user.id),
        ).fetchone()
        if deleted is None:
            raise HTTPException(404, "Bot não encontrado.")
        conn.execute(
            "DELETE FROM push_deliveries WHERE bot_id = %s AND user_id = %s",
            (bot_id, user.id),
        )
        try:
            browser.reset(bot_id, retire=True)
        except browser.BrowserUnavailable as exc:
            raise HTTPException(
                503, "O bot foi mantido porque não foi possível limpar o navegador. Tente novamente."
            ) from exc
        try:
            workstation.reset(bot_id, retire=True)
        except (workstation.Unavailable, workstation.SetupError) as exc:
            raise HTTPException(
                503, "O bot foi mantido porque não foi possível apagar a máquina de desenvolvimento."
            ) from exc
        conn.execute(
            "SELECT pg_notify('dot_events', %s)",
            (json.dumps({"type": "bot_deleted", "user_id": str(user.id), "bot_id": str(bot_id)}),),
        )
    return Response(status_code=204)


@router.get("/templates")
def template_catalog(
    conn: DB, user: CurrentUser,
    q: Annotated[str, Query(max_length=80)] = "",
    mine: bool = False,
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
) -> templates.Catalog:
    return templates.list_templates(conn, user.id, q.strip(), mine, page)


@router.post("/templates/preview")
def preview_template(payload: templates.TemplatePackage, user: CurrentUser) -> templates.TemplatePackage:
    return payload


@router.post("/templates", status_code=201)
def publish_template(payload: templates.Publication, conn: DB, user: CurrentUser) -> templates.Listing:
    with conn.transaction():
        owned_bot(conn, user, payload.bot_id)
        return templates.publish(conn, user.id, payload.template)


@router.post("/templates/import", status_code=201)
def import_template(payload: templates.TemplateImport, conn: DB, user: CurrentUser) -> Bot:
    with conn.transaction():
        return insert_bot(payload.template.bot.model_copy(update={"name": payload.name}), conn, user)


@router.post("/templates/{template_id}/install", status_code=201)
def install_template(
    template_id: UUID, payload: templates.TemplateInstall, conn: DB, user: CurrentUser
) -> Bot:
    with conn.transaction():
        row = conn.execute(
            "SELECT template FROM bot_templates WHERE id = %s FOR SHARE", (template_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Template não encontrado.")
        package = templates.TemplatePackage.model_validate(row["template"])
        return insert_bot(package.bot.model_copy(update={"name": payload.name}), conn, user)


@router.post("/templates/{template_id}/unpublish", status_code=204)
def unpublish_template(template_id: UUID, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        cursor = conn.execute(
            "DELETE FROM bot_templates WHERE id = %s AND publisher_id = %s",
            (template_id, user.id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(404, "Template não encontrado.")
    return Response(status_code=204)


BOT_ICON_COLORS = {
    "teal": "#4fb8a4", "violet": "#8b5cf6", "pink": "#ec4899", "sky": "#3b82f6",
    "moss": "#4ade80", "ember": "#f97316", "gold": "#facc15", "pearl": "#e7e5e4",
}


def _bot_icon_png(name: str, color: str, shape: str) -> bytes:
    import io

    from PIL import Image, ImageDraw, ImageFont

    hex_color = BOT_ICON_COLORS.get(color, "#e7e5e4")
    rgb = tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    image = Image.new("RGBA", (192, 192), (16, 16, 20, 255))
    draw = ImageDraw.Draw(image)
    if shape == "square":
        draw.rounded_rectangle([28, 28, 164, 164], radius=36, fill=rgb)
    elif shape == "bean":
        draw.ellipse([18, 52, 174, 140], fill=rgb)
    elif shape == "flower":
        for cx, cy in ((96, 48), (144, 96), (96, 144), (48, 96)):
            draw.ellipse([cx - 30, cy - 30, cx + 30, cy + 30], fill=rgb)
        draw.ellipse([66, 66, 126, 126], fill=rgb)
    else:
        draw.ellipse([28, 28, 164, 164], fill=rgb)
    initials = "".join(word[0] for word in name.split()[:2]).upper() or "Z"
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 72)
    except OSError:
        font = ImageFont.load_default(size=72)
    luminance = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
    ink = (17, 17, 17) if luminance > 150 else (255, 255, 255)
    box = draw.textbbox((0, 0), initials, font=font)
    draw.text(
        ((192 - (box[2] - box[0])) / 2 - box[0], (192 - (box[3] - box[1])) / 2 - box[1]),
        initials, font=font, fill=ink,
    )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@router.get("/bots/{bot_id}/icon.png")
def bot_icon(bot_id: UUID, conn: DB) -> Response:
    """Ícone do agente para notificações PWA: só nome/cores públicas do bot, sem segredos."""
    with conn.transaction():
        row = conn.execute(
            "SELECT name, color, shape FROM bots WHERE id = %s", (bot_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Bot não encontrado.")
    return Response(
        _bot_icon_png(row["name"], row["color"], row["shape"]),
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/bots/{bot_id}/browser")
def bot_browser(bot_id: UUID, conn: DB, user: CurrentUser) -> browser.BrowserStatus:
    owned_bot(conn, user, bot_id)
    return connections.seen(conn, bot_id, browser.status(bot_id))


@router.post("/bots/{bot_id}/browser/reset", status_code=204)
def reset_bot_browser(bot_id: UUID, conn: DB, user: CurrentUser) -> Response:
    owned_bot(conn, user, bot_id)
    try:
        browser.reset(bot_id)
    except browser.BrowserUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    return Response(status_code=204)


class DesktopMachineInput(Payload):
    name: str = ""
    platform: str = ""
    app_version: str = ""


class DesktopDeviceStart(Payload):
    name: str = ""
    platform: str = ""
    app_version: str = ""


class DesktopDeviceAuthorize(Payload):
    user_code: str = ""


@router.post("/desktop/device/start")
def start_desktop_device(
    payload: DesktopDeviceStart, request: Request, conn: DB,
) -> dict:
    """Login por código (sem sessão): o app pede o código e abre o navegador."""
    if not desktop.start_allowed(client_ip(request)):
        raise HTTPException(429, "Muitas tentativas. Aguarde alguns minutos.")
    started = desktop.start_device(conn, payload.name, payload.platform, payload.app_version)
    return {
        **started,
        "verification_url": f"{public_base(request)}/desktop-pair?code={started['user_code']}",
        "expires_in": desktop.DEVICE_CODE_TTL_SECONDS,
        "interval": 3,
    }


@router.get("/desktop/device/info")
def desktop_device_info(conn: DB, user_code: str = "") -> dict:
    try:
        return desktop.device_info(conn, user_code)
    except desktop.DeviceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.post("/desktop/device/authorize")
def authorize_desktop_device(payload: DesktopDeviceAuthorize, conn: DB, user: CurrentUser) -> dict:
    try:
        return desktop.authorize_device(conn, user, payload.user_code)
    except desktop.DeviceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    except desktop.DesktopLimit as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/desktop/device/token")
def exchange_desktop_device(conn: DB, device_code: str = "") -> dict:
    try:
        return desktop.exchange_device(conn, device_code)
    except desktop.DeviceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


def _desktop_machine_from_request(conn: Connection, request: Request) -> dict:
    machine = desktop.machine_by_token(conn, request.headers.get("x-desktop-token"))
    if machine is None:
        raise HTTPException(401, "Computador não pareado.")
    return machine


@router.post("/desktop/session-code")
def create_desktop_session_code(request: Request, conn: DB) -> dict:
    """Login único: o app troca um código de 60 s por uma sessão web na janela."""
    machine = _desktop_machine_from_request(conn, request)
    if not desktop.start_allowed(f"machine:{machine['id']}"):
        raise HTTPException(429, "Muitas tentativas. Aguarde alguns minutos.")
    code = desktop.create_session_code(conn, machine)
    return {"code": code, "expires_in": desktop.SESSION_CODE_TTL_SECONDS}


@router.get("/desktop/session")
def exchange_desktop_session(conn: DB, code: str = "") -> Response:
    try:
        exchanged = desktop.exchange_session_code(conn, code)
    except desktop.DeviceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    token = secrets.token_urlsafe(32)
    with conn.transaction():
        # Trava a máquina antes de inserir: se a revogação correr no meio, ou
        # ela espera e apaga esta sessão junto, ou o computador já sumiu e a
        # troca é recusada aqui (sem sessão órfã autenticada).
        machine = conn.execute(
            "SELECT 1 FROM desktop_machines WHERE id = %s FOR UPDATE",
            (exchanged["machine_id"],)).fetchone()
        if machine is None:
            raise HTTPException(
                410, "Este computador foi revogado. Entre de novo pelo aplicativo.")
        conn.execute(
            """INSERT INTO sessions (token_hash, user_id, expires_at, desktop_machine_id)
               VALUES (%s, %s, clock_timestamp() + %s * interval '1 second', %s)""",
            (token_hash(token), exchanged["user_id"], SESSION_SECONDS, exchanged["machine_id"]),
        )
        conn.execute(
            "UPDATE users SET last_seen_at = now() WHERE id = %s", (exchanged["user_id"],))
        enterprise.audit(
            conn, exchanged["company_id"], exchanged["user_id"], "desktop.session",
            f"App desktop · {exchanged['machine_name']}")
    response = RedirectResponse(url="/", status_code=302)
    sessions.set_cookie(response, token)
    return response


@router.delete("/desktop/me", status_code=204)
def delete_desktop_me(request: Request, conn: DB) -> Response:
    """Sair da conta pelo app: encerra o pareamento e as sessões web dele."""
    if not desktop.revoke_machine_by_token(conn, request.headers.get("x-desktop-token")):
        raise HTTPException(401, "Computador não pareado.")
    return Response(status_code=204)


@router.get("/desktop/activity")
def desktop_activity(conn: DB, user: CurrentUser) -> list[dict]:
    """O que os bots fizeram no computador desta pessoa (últimos 30 dias)."""
    return [
        {
            "id": row["id"], "tool": row["tool"], "target": row["target"],
            "result_summary": row["result_summary"], "bot_name": row["bot_name"],
            "created_at": row["created_at"],
        }
        for row in desktop.activity_for_user(conn, user)
    ]


@router.get("/desktop/latest-release")
def desktop_latest_release(user: CurrentUser) -> dict:
    """Link e versão do instalador mais recente do app (página de download)."""
    return desktop.latest_release()


@router.post("/desktop/machines", status_code=201)
def create_desktop_machine(payload: DesktopMachineInput, conn: DB, user: CurrentUser) -> dict:
    """Pareia um computador (app desktop). O token aparece só nesta resposta."""
    try:
        machine = desktop.create_machine(
            conn, user, payload.name, payload.platform, payload.app_version)
    except desktop.DesktopLimit as exc:
        raise HTTPException(409, str(exc)) from exc
    return {
        "id": str(machine["id"]), "name": machine["name"], "platform": machine["platform"],
        "app_version": machine["app_version"], "token": machine["token"],
        "online": False,
    }


@router.get("/desktop/machines")
def list_desktop_machines(conn: DB, user: CurrentUser) -> list[dict]:
    return [
        {
            "id": str(machine["id"]), "name": machine["name"],
            "platform": machine["platform"], "app_version": machine["app_version"],
            "last_seen_at": machine["last_seen_at"], "created_at": machine["created_at"],
            "online": machine["online"], "web_session": machine.get("web_session", False),
        }
        for machine in desktop.list_machines(conn, user)
    ]


@router.delete("/desktop/machines/{machine_id}", status_code=204)
def delete_desktop_machine(machine_id: UUID, conn: DB, user: CurrentUser) -> Response:
    if not desktop.revoke_machine(conn, user, machine_id):
        raise HTTPException(404, "Computador não encontrado.")
    return Response(status_code=204)


class DesktopRpcInput(Payload):
    machine_id: str | None = None
    bot_id: str | None = None
    method: str = ""
    params: dict = {}
    timeout: float = 65


class DesktopStatusInput(Payload):
    machine_ids: Annotated[list[BotId], Field(max_length=100)]


@app.post("/api/internal/desktop/status")
def desktop_internal_status(payload: DesktopStatusInput, request: Request) -> dict:
    expected = os.getenv("BROWSER_TOKEN", "")
    if not expected or not secrets.compare_digest(
            request.headers.get("x-browser-token", ""), expected):
        raise HTTPException(401, "Token inválido.")
    return {"machines": {
        str(machine_id): desktop.hub.capabilities(str(machine_id))
        for machine_id in payload.machine_ids
        if desktop.hub.connected(str(machine_id))
        and not desktop.hub.capabilities(str(machine_id)).get("paused")
    }}


@app.post("/api/internal/desktop/rpc")
async def desktop_internal_rpc(payload: DesktopRpcInput, request: Request) -> dict:
    """Ponte do worker para o computador: o WebSocket mora neste processo.

    Autenticado pelo token interno dos navegadores (X-Browser-Token), o mesmo
    que protege o serviço em nuvem. Só os próprios serviços chamam.
    """
    import secrets as _secrets

    expected = os.getenv("BROWSER_TOKEN", "")
    if not expected or not _secrets.compare_digest(
            request.headers.get("x-browser-token", ""), expected):
        raise HTTPException(401, "Token inválido.")
    machine_id = payload.machine_id
    if not machine_id and payload.bot_id:
        try:
            machine_id = await asyncio.to_thread(desktop.machine_for_bot, UUID(payload.bot_id))
        except ValueError:
            machine_id = None
    if not machine_id:
        return {"ok": False, "error": {"message": "O computador não está conectado.", "status": 503}}
    try:
        result = await desktop.hub.call(
            machine_id, payload.method, payload.params or {},
            min(max(payload.timeout, 1), 180))
    except desktop.DesktopOffline as exc:
        return {"ok": False, "error": {"message": str(exc), "status": 503}}
    except desktop.DesktopRpcError as exc:
        return {"ok": False, "error": {"message": str(exc), "status": exc.status}}
    return {"ok": True, "result": result}


class DesktopNotifyInput(Payload):
    machine_id: str = ""
    payload: dict = {}


@app.post("/api/internal/desktop/notify")
async def desktop_internal_notify(payload: DesktopNotifyInput, request: Request) -> dict:
    """Entrega um aviso ao app desktop (chamado pelo worker via HTTP interno)."""
    import secrets as _secrets

    expected = os.getenv("BROWSER_TOKEN", "")
    if not expected or not _secrets.compare_digest(
            request.headers.get("x-browser-token", ""), expected):
        raise HTTPException(401, "Token inválido.")
    if not desktop.hub.connected(payload.machine_id):
        return {"delivered": False}
    try:
        await desktop.hub.notify(payload.machine_id, {"kind": "notify", **(payload.payload or {})})
    except desktop.DesktopOffline:
        return {"delivered": False}
    return {"delivered": True}


@app.websocket("/api/desktop/connect")
async def desktop_connect(websocket: WebSocket) -> None:
    """Conexão longa do app desktop (autenticada pelo token de pareamento)."""
    browser.set_loop(asyncio.get_running_loop())
    machine = await asyncio.to_thread(
        desktop.machine_for_token, websocket.headers.get("x-desktop-token"))
    if machine is None:
        await websocket.close(code=1008, reason="Token inválido.")
        return
    minimum = os.getenv("DESKTOP_MIN_VERSION", "").strip()
    if minimum and not desktop.version_at_least(
            websocket.headers.get("x-desktop-version", ""), minimum):
        # Aceita antes de fechar: fechar a seco vira HTTP 403 no upgrade e o
        # app nunca recebe o código/motivo para mostrar o pedido de update.
        await websocket.accept()
        await websocket.close(code=1008, reason="Atualize o app ZaiZai para continuar.")
        return
    await websocket.accept()
    await asyncio.to_thread(desktop.touch_machine, str(machine["id"]))
    await desktop.hub.handle(websocket, str(machine["id"]))


def websocket_owner(token: str | None, origin: str | None, host: str | None, bot_id: UUID) -> bool:
    if not token or not origin or not host or urlsplit(origin).netloc != host:
        return False
    with connect() as conn:
        try:
            user = require_user(conn, token)
            owned_bot(conn, user, bot_id)
        except HTTPException:
            return False
    return not user.closed or user.company_access


APP_URLS = {app.id: app.url for app in browser.APPS}


@app.websocket("/api/bots/{bot_id}/browser/stream")
async def bot_browser_stream(websocket: WebSocket, bot_id: UUID, app_id: str | None = None) -> None:
    allowed = await asyncio.to_thread(
        websocket_owner,
        websocket.cookies.get(SESSION_COOKIE),
        websocket.headers.get("origin"),
        websocket.headers.get("host"),
        bot_id,
    )
    if not allowed:
        await websocket.close(code=1008, reason="Sessão inválida.")
        return
    token = websocket.cookies.get(SESSION_COOKIE)
    origin = websocket.headers.get("origin")
    host = websocket.headers.get("host")

    async def still_authorized() -> bool:
        return await asyncio.to_thread(websocket_owner, token, origin, host, bot_id)

    await websocket.accept()
    browser.set_loop(asyncio.get_running_loop())
    machine_id = await asyncio.to_thread(browser.stream_machine, bot_id)
    if machine_id:
        await browser.proxy_desktop(
            websocket, bot_id, machine_id, APP_URLS.get(app_id or ""), still_authorized)
        return
    await browser.proxy(websocket, bot_id, APP_URLS.get(app_id or ""), still_authorized)


@dataclass
class VoiceCallSetup:
    user: User
    bot_id: UUID | None
    bot_name: str
    conversation_id: UUID
    plan: credits.Plan
    instructions: str
    names: list[str]
    voice: str = ""
    context_cleared_at: datetime | None = None


GUIDE_VOICE = (
    "Você é a assistente principal do ZaiZai: ajuda a pessoa a organizar o trabalho, "
    "tirar dúvidas e montar a equipe de bots."
)


def voice_call_setup(
    token: str | None, origin: str | None, host: str | None, bot_id: UUID | None
) -> VoiceCallSetup | str:
    """Confere sessão, origem, política de IA, bot e saldo. Devolve o motivo em texto quando recusa."""
    if not token or not origin or not host or urlsplit(origin).netloc != host:
        return "Sessão inválida. Entre de novo."
    with connect() as conn:
        try:
            user = require_user(conn, token)
        except HTTPException:
            return "Sessão inválida. Entre de novo."
        if user.closed:
            return trial.CLOSED
        reason = voice.unavailable_reason(user.allow_external_ai)
        if reason:
            return reason
        with conn.transaction():
            bots = conn.execute(
                "SELECT id, name, instructions, tone FROM bots WHERE company_id = %s AND user_id = %s",
                (user.company_id, user.id),
            ).fetchall()
            bot = next((row for row in bots if row["id"] == bot_id), None)
            if bot_id is not None and bot is None:
                return "Bot não encontrado."
            conversation_id = conversation_for(conn, user, bot_id)
            conversation = conn.execute(
                """SELECT cleared_through_message_id, context_cleared_at, context_summary
                   FROM conversations WHERE id = %s FOR SHARE""",
                (conversation_id,),
            ).fetchone()
            assert conversation is not None
            recent = conn.execute(
                """SELECT role, content, bot_name FROM messages
                   WHERE conversation_id = %s AND id > %s AND kind = 'text' AND content <> ''
                   ORDER BY id DESC LIMIT 8""",
                (conversation_id, conversation["cleared_through_message_id"]),
            ).fetchall()
            prefs = voice_prefs(conn, user, bot_id)
            docs = memory.load_docs(conn, user.company_id, user.id)
            mems = memory.load(
                conn, user.company_id, user.id, since=conversation["context_cleared_at"])
        meter = credits.Meter(conn, user.company_id, user.id, False)
        try:
            with conn.transaction():
                plan = meter.plan("avancado")
        except credits.LimitReached as exc:
            return str(exc)
    bot_name = bot["name"] if bot else HANNI_NAME
    persona = f"{bot['instructions']} Tom: {bot['tone']}." if bot else GUIDE_VOICE
    history = [
        ("Pessoa" if row["role"] == "user" else row["bot_name"] or bot_name, row["content"])
        for row in reversed(recent)
    ]
    # A ligação enxerga o mesmo contexto do chat: resumo compactado, AGENTS.md,
    # MEMORY.md e memória longa — não só as últimas falas.
    notes = []
    if conversation["context_summary"]:
        notes.append("Resumo do trecho antigo desta conversa:\n" + conversation["context_summary"][:1500])
    if docs.get("agents"):
        notes.append("Instruções gerais da pessoa (AGENTS.md):\n" + docs["agents"][:1500])
    if curated := memory.curated(docs):
        notes.append("Memória curada (ficha da empresa e MEMORY.md):\n" + curated[:6000])
    if mems:
        notes.append("Fatos guardados:\n" + "\n".join(f"- {item.text}" for item in mems[:20]))
    return VoiceCallSetup(
        user, bot_id, bot_name, conversation_id, plan,
        voice.call_instructions(
            bot_name, persona, history, prefs["style"], "\n\n".join(notes)),
        [row["name"] for row in bots],
        prefs["voice"], conversation["context_cleared_at"],
    )


def voice_call_save(setup: VoiceCallSetup, result: voice.CallResult) -> None:
    """Guarda as falas da ligação como mensagens do chat e cobra o uso."""
    seconds = int(result.usage.seconds)
    ended = {"limit": "Ligação encerrada no limite de tempo", "dropped": "Ligação caiu"}.get(
        result.reason, "Ligação encerrada")
    with connect() as conn:
        with conn.transaction():
            conversation = conn.execute(
                "SELECT context_cleared_at FROM conversations WHERE id = %s FOR NO KEY UPDATE",
                (setup.conversation_id,),
            ).fetchone()
            if conversation and conversation["context_cleared_at"] == setup.context_cleared_at:
                tag = {"source": "voice", "call": True}
                for line in result.spoken():
                    if line.role == "user":
                        append_message(conn, setup.conversation_id, "user", line.text, payload=tag)
                    else:
                        append_message(conn, setup.conversation_id, "assistant", line.text, setup.bot_name, tag)
                post(conn, setup.conversation_id, f"{ended} · {seconds // 60}:{seconds % 60:02d}",
                     setup.bot_name, "status", tag)
            usage.save(conn, setup.user.company_id, setup.user.id, setup.bot_id, [result.usage.event()])
        spent = credits.credits_for(setup.plan.tier, [result.usage.event()], credits.TYPICAL_VOICE)
        credits.Meter(conn, setup.user.company_id, setup.user.id, False).charge(
            setup.plan, spent, setup.bot_id, "voice")


@app.websocket("/api/voice/call")
async def voice_call(websocket: WebSocket, bot_id: UUID | None = None) -> None:
    """Ligação por voz: ponte entre o navegador e o modelo realtime. A chave fica aqui no servidor."""
    setup = await asyncio.to_thread(
        voice_call_setup,
        websocket.cookies.get(SESSION_COOKIE),
        websocket.headers.get("origin"),
        websocket.headers.get("host"),
        bot_id,
    )
    await websocket.accept()
    if isinstance(setup, str):
        await websocket.send_json({"type": "error", "message": setup})
        await websocket.close(code=1008)
        return
    try:
        await voice.wait_for_slot(str(setup.user.id))
        with voice.call_slot(str(setup.user.id)):
            result = await voice.call(websocket, setup.instructions, setup.names, voice=setup.voice)
    except voice.VoiceError as exc:
        with suppress(Exception):
            await websocket.send_json({"type": "error", "message": str(exc)})
            await websocket.close(code=1011)
        return
    await asyncio.to_thread(voice_call_save, setup, result)
    with suppress(Exception):
        await websocket.send_json({"type": "ended", "reason": result.reason})
        await websocket.close()


@router.post("/bots/{bot_id}/browser/agent")
def control_bot_agent(bot_id: UUID, payload: AgentCommand, conn: DB, user: CurrentUser) -> dict:
    """Assumir controle, devolver ao bot ou parar o modo agente pelo chat."""
    owned_bot(conn, user, bot_id)
    if payload.command == "stop":
        # Banco primeiro: se o serviço estiver travado, o cartão/job conclui igual
        # e a tela sai do "running" órfão na hora (o resto é best-effort).
        with conn.transaction():
            jobs.stop_bot_browse(conn, bot_id)
    try:
        state = browser.agent_control(bot_id, payload.command)
    except browser.BrowserUnavailable as exc:
        if payload.command == "stop":
            return {"active": False, "paused": False}
        raise HTTPException(503, str(exc)) from exc
    return {"active": not state.get("gone"), "paused": bool(state.get("paused"))}


@router.post("/attachments", status_code=201)
async def upload_attachment(
    request: Request, dot_session: SessionToken = None
) -> attachments.AttachmentInfo:
    """Recebe o arquivo cru no corpo; o nome vem em X-File-Name (codificado como URL)."""
    user = await asyncio.to_thread(user_from_token, dot_session)
    if user is None:
        raise HTTPException(401, "Entre para acessar o ZaiZai.")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > attachments.MAX_BYTES:
        raise HTTPException(413, "O arquivo passa de 10 MB.")
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > attachments.MAX_BYTES:
            raise HTTPException(413, "O arquivo passa de 10 MB.")
    name = unquote(request.headers.get("x-file-name", ""))
    mime = request.headers.get("content-type", "application/octet-stream")

    def store() -> attachments.AttachmentInfo:
        with connect() as conn, conn.transaction():
            return attachments.save(conn, user.company_id, user.id, name, mime, bytes(data))

    try:
        return await asyncio.to_thread(store)
    except attachments.AttachmentError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/attachments/library")
def attachment_library(
    conn: DB, user: CurrentUser, q: str = "", kind: str = "",
    limit: int = 60, offset: int = 0,
) -> dict:
    """Biblioteca da pessoa: arquivos enviados e gerados, com busca, filtros e origem."""
    with conn.transaction():
        return attachments.library(
            conn, user.company_id, user.id, query=q, kind=kind,
            limit=min(max(limit, 1), 200), offset=max(offset, 0),
        )


@router.get("/attachments/{attachment_id}")
def download_attachment(attachment_id: UUID, conn: DB, user: CurrentUser) -> Response:
    try:
        [row] = attachments.owned(conn, user.company_id, user.id, [attachment_id])
    except attachments.AttachmentError as exc:
        raise HTTPException(404, str(exc)) from exc
    image = row["mime"] in attachments.IMAGE_TYPES
    # Só imagens abrem na página; o resto baixa como arquivo (um .html nunca roda aqui).
    disposition = "inline" if image else "attachment"
    return Response(
        bytes(row["data"]),
        media_type=row["mime"] if image else "application/octet-stream",
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(row['name'], safe='')}",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@router.get("/usage")
def usage_summary(conn: DB, user: CurrentUser) -> dict:
    """Admins veem a empresa inteira; membros veem o próprio uso."""
    with conn.transaction():
        result = usage.summary(conn, user.company_id, None if user.role == "admin" else user.id)
    result["browser"] = browser.capacity()
    return result


def uses_own_ai(conn: Connection, user: User) -> bool:
    integration = active_integration(conn, IntegrationOwner(user.company_id, user.id))
    return bool(integration and (user.allow_external_ai or integration.local))


@router.get("/credits")
def credit_status(conn: DB, user: CurrentUser) -> dict:
    """Saldo da franquia, limites, pacotes e quanto cada nível gasta por resposta."""
    with conn.transaction():
        status = credits.public_status(
            conn, user.company_id, user.id, uses_own_ai(conn, user)
        )
        status["plan"] = enterprise.company_limits(conn, user.company_id)["label"]
        links = billing.links(conn)
        status["catalog"] = [{**item, "link": links.get(item["sku"], "")} for item in status["catalog"]]
        status["admin"] = user.role == "admin"
        status["pix"] = pix.on(conn, user.company_id)
        if status["admin"]:
            status["packs"] = [{**pack, "pix": pix.charge_of(conn, user.company_id, pack["id"])} for pack in status["packs"]]
    status["demo"] = demo_mode()
    return status


class CreditSettings(Payload):
    daily_pct: Annotated[int, Field(ge=1, le=100)]
    weekly_pct: Annotated[int, Field(ge=1, le=100)]
    person_factor: Annotated[float, Field(ge=1, le=20)]
    agent_task_cap: Annotated[int, Field(ge=10, le=5000)]
    econ_daily_credits: Annotated[int, Field(ge=0, le=10000)]
    agent_tasks_daily: Annotated[int, Field(ge=0, le=10000)]
    auto_advanced_pct: Annotated[int, Field(ge=0, le=100)] | None = None


@router.post("/credits/settings", status_code=204)
def save_credit_settings(payload: CreditSettings, conn: DB, user: WorkspaceAdmin) -> Response:
    if payload.weekly_pct < payload.daily_pct:
        raise HTTPException(422, "O limite da semana não pode ser menor que o do dia.")
    with conn.transaction():
        conn.execute(
            """UPDATE companies SET daily_pct = %s, weekly_pct = %s, person_factor = %s,
                   agent_task_cap = %s, econ_daily_credits = %s, agent_tasks_daily = %s,
                   auto_advanced_pct = COALESCE(%s, auto_advanced_pct) WHERE id = %s""",
            (
                payload.daily_pct,
                payload.weekly_pct,
                payload.person_factor,
                payload.agent_task_cap,
                payload.econ_daily_credits,
                payload.agent_tasks_daily,
                payload.auto_advanced_pct,
                user.company_id,
            ),
        )
        audit(conn, user.company_id, user.id, "credits.settings", "limites de créditos")
    return Response(status_code=204)


class SuggestInput(Payload):
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


# Apps de mensagem: o bot escreve, mas quem envia é sempre a pessoa.
@router.post("/bots/{bot_id}/browser/suggest")
def suggest_reply(bot_id: UUID, payload: SuggestInput, conn: DB, user: CurrentUser) -> dict:
    """Copiloto "Como respondo?": lê a conversa aberta no navegador e rascunha a resposta."""
    with conn.transaction():
        row = conn.execute(
            """SELECT id, name, instructions, focus, tone, model_tier, skills FROM bots
               WHERE id = %s AND company_id = %s AND user_id = %s""",
            (bot_id, user.company_id, user.id),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Bot não encontrado.")
        owner = IntegrationOwner(user.company_id, user.id)
        integration, card = active_integration(conn, owner), memory.company_text(conn, user.company_id, user.id)
    profile = BotProfile(**{k: v for k, v in row.items() if k != "id"}).with_skills()
    try:
        page = browser.page_snapshot(bot_id)
    except browser.BrowserUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    if page.get("gone") or not str(page.get("text", "")).strip():
        raise HTTPException(409, "Abra a conversa no navegador do bot primeiro.")
    build, byok = workspace_provider(owner, integration, user.allow_external_ai)
    meter = credits.Meter(conn, user.company_id, user.id, byok)
    context = DraftContext(
        bot=profile,
        url=str(page.get("url", ""))[:2000],
        title=str(page.get("title", ""))[:300],
        # O fim da página costuma ser a conversa mais recente.
        text=str(page.get("text", ""))[-8000:],
        note=payload.note, company=card,
    )
    with usage.recording() as calls:
        try:
            with meter.reserve(profile.model_tier) as plan:
                draft = build(plan.tier).draft_reply(context)
                meter.charge(
                    plan, credits.credits_for(plan.tier, calls, credits.TYPICAL_SUGGEST),
                    bot_id, "suggest",
                )
        except credits.LimitReached as exc:
            raise HTTPException(402, str(exc)) from exc
        except ProviderError as exc:
            raise HTTPException(502, str(exc)) from exc
        finally:
            if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                conn.rollback()
            with conn.transaction():
                usage.save(conn, user.company_id, user.id, bot_id, calls)
    return {
        "summary": draft.summary,
        "draft": draft.draft,
        "econ": plan.econ,
        "locked_send": browser.send_locked(str(page.get("url", ""))),
    }


@router.get("/platform/overview")
def platform_overview(conn: DB, user: PlatformAdmin) -> dict:
    with conn.transaction():
        return platform.overview(conn, usage.TIMEZONE)


@router.get("/platform/users")
def platform_users(
    conn: DB,
    user: PlatformAdmin,
    q: Annotated[str, Query(max_length=120)] = "",
) -> list[dict]:
    with conn.transaction():
        return platform.users(conn, q.strip())


@router.get("/platform/audit")
def platform_audit(
    conn: DB,
    user: PlatformAdmin,
    q: Annotated[str, Query(max_length=120)] = "",
    action: Annotated[str, Query(max_length=40, pattern=r"^[a-z_.]*$")] = "",
    company: UUID | None = None,
    initiator: Annotated[str, Query(pattern=r"^(person|nobody)?$")] = "",
) -> list[dict]:
    with conn.transaction():
        return platform_tools.history(conn, q.strip(), action, company, initiator)


def public_base(request: Request) -> str:
    """Endereço do app para links de convite: painel (public_url), DOT_PUBLIC_URL, senão a origem."""
    from .platform import get_setting_cached

    origin = urlsplit(request.headers.get("origin", ""))
    return (
        (get_setting_cached("public_url") or "").strip().rstrip("/")
        or os.getenv("DOT_PUBLIC_URL", "").strip()
        or (f"{origin.scheme}://{origin.netloc}" if origin.scheme in {"http", "https"} else "")
        or str(request.base_url)
    )


def send_invite_mail(created: dict) -> bool:
    mail = signups.welcome_mail()
    return mail is not None and signups.send_welcome(mail, created)


@router.get("/platform/costs")
def platform_costs(conn: DB, user: PlatformAdmin) -> dict:
    """Quanto custa manter a plataforma de pé: uso estimado do Token Plan, e-mail e cota Go."""
    with conn.transaction():
        return platform_tools.costs(conn)


@router.post("/platform/reserve/test")
def test_reserve(user: PlatformAdmin) -> dict:
    """O dono confere a IA reserva sem derrubar a principal."""
    return fallback.check()


@router.get("/platform/metrics")
def platform_metrics(conn: DB, user: PlatformAdmin) -> dict:
    with conn.transaction():
        data = platform_tools.metrics(conn, usage.TIMEZONE)
        data |= {"cost": cost_guard.alerts(conn, usage.TIMEZONE), "reserve": cost_guard.reserve_status(conn)}
        own_credits = credits.public_status(
            conn, user.company_id, user.id, uses_own_ai(conn, user)
        )
    return {
        **data,
        "services": platform_tools.services(),
        "mail": mail_status(),
        "primary_ai": {
            "provider": os.getenv("LLM_PROVIDER", "mock"),
            "model": tier_model("equilibrado", conn) or None,
            "host": urlsplit(os.getenv("LLM_BASE_URL", "")).hostname,
        },
        "own_credits": {
            "mode": own_credits["mode"],
            "month": own_credits["month"],
            "packs_left": own_credits["packs_left"],
        },
    }


@router.get("/platform/errors")
def platform_errors(
    conn: DB,
    user: PlatformAdmin,
    days: Annotated[int, Query(ge=1, le=90)] = 7,
    company: UUID | None = None,
) -> dict:
    with conn.transaction():
        return platform_tools.errors(conn, days, company)


@router.get("/platform/companies/{company_id}")
def platform_company_detail(company_id: UUID, conn: DB, user: PlatformAdmin) -> dict:
    try:
        with conn.transaction():
            return platform_tools.company(conn, company_id, usage.TIMEZONE)
    except platform.PlatformError as exc:
        raise HTTPException(exc.status, exc.detail) from exc


class NewCompany(Payload):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    email: Email


@router.post("/platform/companies", status_code=201)
def platform_create_company(
    payload: NewCompany, request: Request, conn: DB, user: PlatformAdmin
) -> dict:
    try:
        with conn.transaction():
            created = platform_tools.create_company(
                conn, user.id, payload.name, payload.email, public_base(request)
            )
    except platform.PlatformError as exc:
        raise HTTPException(exc.status, exc.detail) from exc
    conn.commit()
    return {**created, "emailed": send_invite_mail(created)}


class CompanyInvite(Payload):
    email: Email
    role: Role = "admin"


@router.post("/platform/companies/{company_id}/invite", status_code=201)
def platform_company_invite(
    company_id: UUID, payload: CompanyInvite, request: Request, conn: DB, user: PlatformAdmin
) -> dict:
    try:
        with conn.transaction():
            created = platform_tools.invite_admin(
                conn, user.id, company_id, payload.email, payload.role, public_base(request)
            )
    except platform.PlatformError as exc:
        raise HTTPException(exc.status, exc.detail) from exc
    conn.commit()
    return {**created, "emailed": send_invite_mail(created)}


@router.post("/platform/companies/{company_id}/sessions/end")
def platform_company_logout(company_id: UUID, conn: DB, user: PlatformAdmin) -> dict:
    try:
        with conn.transaction():
            return {"ended": platform_tools.end_company_sessions(conn, user.id, company_id)}
    except platform.PlatformError as exc:
        raise HTTPException(exc.status, exc.detail) from exc


@router.post("/platform/users/{user_id}/sessions/end")
def platform_user_logout(user_id: UUID, conn: DB, user: PlatformAdmin) -> dict:
    try:
        with conn.transaction():
            return {"ended": platform_tools.end_user_sessions(conn, user.id, user_id)}
    except platform.PlatformError as exc:
        raise HTTPException(exc.status, exc.detail) from exc


@router.post("/platform/users/{user_id}/impersonate")
def platform_impersonate(
    user_id: UUID, response: Response, conn: DB, user: PlatformAdmin,
    dot_session: SessionToken = None,
) -> dict:
    if user.company_access or user.impersonated_by:
        raise HTTPException(409, "Saia do acesso atual antes de entrar como outra pessoa.")
    token = secrets.token_urlsafe(32)
    try:
        with conn.transaction():
            platform_tools.impersonate(conn, user.id, user_id, token_hash(token))
    except platform.PlatformError as exc:
        raise HTTPException(exc.status, exc.detail) from exc
    sessions.set_cookie(response, dot_session or "", name=ADMIN_SESSION_COOKIE)
    sessions.set_cookie(response, token, seconds=platform_tools.IMPERSONATION_SECONDS)
    return {"ok": True}


def _restore_admin_session(
    conn: DB,
    dot_session: SessionToken = None,
    dot_admin_session: AdminSessionToken = None,
) -> Response:
    """Encerra a sessão temporária (entrar como / acessar empresa) e volta a sessão do super admin."""
    if dot_session:
        conn.execute(
            "DELETE FROM sessions WHERE token_hash = %s AND impersonator_id IS NOT NULL",
            (token_hash(dot_session),),
        )
        conn.commit()
    response = Response(status_code=204)
    response.delete_cookie(ADMIN_SESSION_COOKIE)
    if dot_admin_session:
        sessions.set_cookie(response, dot_admin_session)
    else:
        response.delete_cookie(SESSION_COOKIE)
    return response


@router.post("/impersonation/end", status_code=204)
def end_impersonation(
    conn: DB,
    dot_session: SessionToken = None,
    dot_admin_session: AdminSessionToken = None,
) -> Response:
    return _restore_admin_session(conn, dot_session, dot_admin_session)


@router.post("/platform/companies/{company_id}/access")
def platform_company_access(
    company_id: UUID, response: Response, conn: DB, user: PlatformAdmin,
    dot_session: SessionToken = None,
) -> dict:
    if user.company_access or user.impersonated_by:
        raise HTTPException(409, "Saia do acesso atual antes de acessar outra empresa.")
    token = secrets.token_urlsafe(32)
    try:
        with conn.transaction():
            platform_tools.access_company(conn, user.id, company_id, token_hash(token))
    except platform.PlatformError as exc:
        raise HTTPException(exc.status, exc.detail) from exc
    sessions.set_cookie(response, dot_session or "", name=ADMIN_SESSION_COOKIE)
    sessions.set_cookie(response, token, seconds=platform_tools.ACCESS_SECONDS)
    return {"ok": True}


@router.post("/company-access/end", status_code=204)
def end_company_access(
    conn: DB,
    dot_session: SessionToken = None,
    dot_admin_session: AdminSessionToken = None,
) -> Response:
    return _restore_admin_session(conn, dot_session, dot_admin_session)


@router.get("/announcements")
def announcements(conn: DB, user: CurrentUser) -> list[dict]:
    with conn.transaction():
        return platform_tools.live_announcements(conn, user.company_id)


class DefaultAgentInput(Payload):
    agent: Literal["opencode", "qwen"] | None = None


def _default_agent_view(conn: Connection) -> dict:
    env_agent = os.getenv("WORKSTATION_DEFAULT_AGENT", "").strip()
    return {
        "agent": workstation.default_agent(conn),
        "configured": platform.get_setting(conn, "workstation_default_agent"),
        "environment": env_agent if env_agent in workstation.SERVER_ENDPOINT_AGENTS else None,
    }


@router.get("/platform/settings/default-agent")
def platform_default_agent_get(conn: DB, user: PlatformAdmin) -> dict:
    with conn.transaction():
        return _default_agent_view(conn)


@router.put("/platform/settings/default-agent")
def platform_default_agent_put(
    payload: DefaultAgentInput, conn: DB, user: PlatformAdmin
) -> dict:
    with conn.transaction():
        platform.set_setting(conn, "workstation_default_agent", payload.agent, user.id)
        return _default_agent_view(conn)


MODEL_SETTING_KEYS = {
    "chat_rapido": "chat_model_rapido", "chat_equilibrado": "chat_model_equilibrado",
    "chat_avancado": "chat_model_avancado", "voice_model": "voice_model",
    "image_model": "image_model", "video_model": "video_model",
}
MODEL_DEFAULTS = {
    "voice_model": "qwen-audio-3.0-realtime-plus",
    "image_model": "qwen-image-2.0-pro", "video_model": "wan2.6-t2v",
}
MODEL_ENV_NAMES = {
    "chat_rapido": "LLM_MODEL_RAPIDO", "chat_equilibrado": "LLM_MODEL",
    "chat_avancado": "LLM_MODEL_AVANCADO", "voice_model": "VOICE_MODEL",
    "image_model": "IMAGE_MODEL", "video_model": "VIDEO_MODEL",
}


def _models_view(conn: Connection) -> dict:
    def entry(name: str) -> dict:
        stored = platform.get_setting(conn, MODEL_SETTING_KEYS[name])
        environment = os.getenv(MODEL_ENV_NAMES[name], "").strip() or None
        value = stored or environment or MODEL_DEFAULTS.get(name)
        if name.startswith("chat_"):
            tier = name.removeprefix("chat_")
            value = stored or tier_model(tier, conn) or None
        return {"value": value, "configured": stored, "environment": environment}

    coding = workstation.server_coding_endpoint("opencode", conn)
    return {
        "models": {name: entry(name) for name in MODEL_SETTING_KEYS},
        "chat": {
            "provider": platform.get_setting(conn, "chat_provider")
            or ("opencode" if os.getenv("LLM_PROVIDER", "").strip() == "opencode" else "server"),
            "configured_provider": platform.get_setting(conn, "chat_provider"),
        },
        "coding": {
            "provider": platform.get_setting(conn, "coding_provider")
            or ("opencode" if (
                os.getenv("WORKSTATION_MODEL", "").strip()
                or os.getenv("WORKSTATION_MODEL_API_KEY", "").strip()
                or os.getenv("OPENCODE_API_KEY", "").strip()
            ) else "server"),
            "configured_provider": platform.get_setting(conn, "coding_provider"),
            "model": coding[1] if coding else None,
            "configured_model": platform.get_setting(conn, "coding_model"),
            "environment_model": (
                os.getenv("WORKSTATION_MODEL", "").strip()
                or os.getenv("LLM_MODEL_CODE", "").strip() or None
            ),
        },
    }


class ModelSettingsInput(Payload):
    chat_rapido: Annotated[str | None, StringConstraints(
        strip_whitespace=True, max_length=200, pattern=r"^[A-Za-z0-9._:/-]*$")] = None
    chat_equilibrado: Annotated[str | None, StringConstraints(
        strip_whitespace=True, max_length=200, pattern=r"^[A-Za-z0-9._:/-]*$")] = None
    chat_avancado: Annotated[str | None, StringConstraints(
        strip_whitespace=True, max_length=200, pattern=r"^[A-Za-z0-9._:/-]*$")] = None
    voice_model: Annotated[str | None, StringConstraints(
        strip_whitespace=True, max_length=200, pattern=r"^[A-Za-z0-9._:/-]*$")] = None
    image_model: Annotated[str | None, StringConstraints(
        strip_whitespace=True, max_length=200, pattern=r"^[A-Za-z0-9._:/-]*$")] = None
    video_model: Annotated[str | None, StringConstraints(
        strip_whitespace=True, max_length=200, pattern=r"^[A-Za-z0-9._:/-]*$")] = None
    chat_provider: Literal["server", "opencode"] | None = None
    coding_provider: Literal["server", "opencode"] | None = None
    coding_model: Annotated[str | None, StringConstraints(
        strip_whitespace=True, max_length=200, pattern=r"^[A-Za-z0-9._:/-]*$")] = None


@router.get("/platform/settings/models")
def platform_models_get(conn: DB, user: PlatformAdmin) -> dict:
    with conn.transaction():
        return _models_view(conn)


@router.put("/platform/settings/models")
def platform_models_put(payload: ModelSettingsInput, conn: DB, user: PlatformAdmin) -> dict:
    values = {name: (getattr(payload, name) or None) for name in MODEL_SETTING_KEYS}
    values["chat_provider"] = payload.chat_provider
    values["coding_provider"] = payload.coding_provider
    values["coding_model"] = payload.coding_model or None
    with conn.transaction():
        for name, value in values.items():
            platform.set_setting(conn, MODEL_SETTING_KEYS.get(name, name), value, user.id)
        return _models_view(conn)


@router.get("/platform/settings/model-catalog")
def platform_model_catalog(conn: DB, user: PlatformAdmin) -> dict:
    return platform_tools.model_catalog()


def _feature_view(conn: Connection, key: str, env_name: str, default: bool) -> dict:
    stored = platform.get_setting(conn, key)
    env_raw = os.getenv(env_name, "").strip().lower()
    if env_name == "WORKSTATION_URL":
        # Aqui o ambiente é uma URL: presença liga, ausência (ou vazio) desliga.
        environment = bool(env_raw) if env_raw else None
    else:
        environment = (env_raw in {"1", "true", "on"}) if env_raw else None
    value = (stored == "1") if stored is not None else (environment if environment is not None else default)
    return {"value": value, "configured": (stored == "1") if stored is not None else None,
            "environment": environment}


def _int_view(conn: Connection, key: str, env_name: str, default: int) -> dict:
    def number(raw: str | None) -> float | None:
        if not raw:
            return None
        try:
            parsed = float(raw)
        except ValueError:
            return None
        return int(parsed) if parsed.is_integer() else parsed

    stored = platform.get_setting(conn, key)
    environment = number(os.getenv(env_name, "").strip() or None)
    value = number(stored)
    if value is None:
        value = environment if environment is not None else default
    return {"value": value, "configured": number(stored), "environment": environment}


def _settings_view(conn: Connection) -> dict:
    mail = mail_status()
    return {
        "agent": _default_agent_view(conn),
        "models": _models_view(conn),
        "features": {
            "signup_requests": _feature_view(conn, "signup_requests_enabled", "DOT_SIGNUP_REQUESTS", True),
            "registration": _feature_view(conn, "registration_enabled", "DOT_SIGNUP_ENABLED", False),
            "voice": _feature_view(conn, "voice_enabled", "VOICE_ENABLED", False),
            "workstation": _feature_view(
                conn, "workstation_enabled", "WORKSTATION_URL", bool(os.getenv("WORKSTATION_URL", "").strip())),
        },
        "mail": {
            "provider": mail["provider"],
            "issue": mail["issue"],
            "configured_provider": platform.get_setting(conn, "email_provider"),
            "mail_from": platform.get_setting(conn, "mail_from")
            or os.getenv("DOT_MAIL_FROM", "").strip() or os.getenv("DOT_SMTP_FROM", "").strip() or None,
            "configured_from": platform.get_setting(conn, "mail_from"),
            "public_url": platform.get_setting(conn, "public_url")
            or os.getenv("DOT_PUBLIC_URL", "").strip().rstrip("/") or None,
            "configured_public_url": platform.get_setting(conn, "public_url"),
        },
        "limits": {
            "voice_max_seconds": _int_view(conn, "voice_max_seconds", "VOICE_MAX_SECONDS", 300),
            "voice_call_max_minutes": _int_view(conn, "voice_call_max_minutes", "VOICE_CALL_MAX_MINUTES", 15),
            "workstation_job_timeout": _int_view(
                conn, "workstation_job_timeout", "WORKSTATION_JOB_TIMEOUT", 1800),
            "llm_timeout": {
                **_int_view(conn, "llm_timeout", "LLM_TIMEOUT", 15),
            },
            "credit_unit_usd": {
                "value": credits.credit_unit_usd(),
                "configured": platform.get_setting(conn, "credit_unit_usd"),
                "environment": os.getenv("CREDIT_UNIT_USD", "").strip() or None,
            },
            "daily_cost_alert_usd": {
                "value": cost_guard.daily_limit(), "configured": platform.get_setting(conn, "daily_cost_alert_usd")},
        },
    }


class PlatformSettingsInput(Payload):
    signup_requests: bool | None = None
    registration: bool | None = None
    voice_enabled: bool | None = None
    workstation_enabled: bool | None = None
    email_provider: Literal["auto", "sendgrid", "smtp", "off"] | None = None
    mail_from: Annotated[str | None, StringConstraints(
        strip_whitespace=True, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")] = None
    public_url: Annotated[str | None, StringConstraints(
        strip_whitespace=True, max_length=300, pattern=r"^https://[^\s/]+$")] = None
    voice_max_seconds: Annotated[int | None, Field(ge=5, le=600)] = None
    voice_call_max_minutes: Annotated[int | None, Field(ge=1, le=120)] = None
    workstation_job_timeout: Annotated[int | None, Field(ge=60, le=3600)] = None
    llm_timeout: Annotated[float | None, Field(ge=5, le=300)] = None
    credit_unit_usd: Annotated[float | None, Field(gt=0, le=1)] = None
    daily_cost_alert_usd: Annotated[float | None, Field(ge=0, le=10_000)] = None


@router.get("/platform/settings")
def platform_settings_get(conn: DB, user: PlatformAdmin) -> dict:
    with conn.transaction():
        return _settings_view(conn)


@router.put("/platform/settings")
def platform_settings_put(
    payload: PlatformSettingsInput, conn: DB, user: PlatformAdmin
) -> dict:
    values: dict[str, str | None] = {
        "signup_requests_enabled": None if payload.signup_requests is None else str(int(payload.signup_requests)),
        "registration_enabled": None if payload.registration is None else str(int(payload.registration)),
        "voice_enabled": None if payload.voice_enabled is None else str(int(payload.voice_enabled)),
        "workstation_enabled": None if payload.workstation_enabled is None else str(int(payload.workstation_enabled)),
        "email_provider": payload.email_provider,
        "mail_from": payload.mail_from or None,
        "public_url": payload.public_url.rstrip("/") if payload.public_url else None,
        "voice_max_seconds": str(payload.voice_max_seconds) if payload.voice_max_seconds is not None else None,
        "voice_call_max_minutes": str(payload.voice_call_max_minutes) if payload.voice_call_max_minutes is not None else None,
        "workstation_job_timeout": str(payload.workstation_job_timeout) if payload.workstation_job_timeout is not None else None,
        "llm_timeout": str(payload.llm_timeout) if payload.llm_timeout is not None else None,
        "credit_unit_usd": str(payload.credit_unit_usd) if payload.credit_unit_usd is not None else None,
        "daily_cost_alert_usd": None if payload.daily_cost_alert_usd is None else str(payload.daily_cost_alert_usd),
    }
    with conn.transaction():
        for key, value in values.items():
            platform.set_setting(conn, key, value, user.id)
        return _settings_view(conn)


@router.get("/platform/announcements")
def platform_announcements(conn: DB, user: PlatformAdmin) -> list[dict]:
    with conn.transaction():
        return platform_tools.announcements(conn)


class AnnouncementInput(Payload):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=280)]
    level: Literal["info", "warning"] = "info"
    company_id: Annotated[UUID, Field(strict=False)] | None = None
    days: Annotated[int, Field(ge=0, le=365)] = 0


@router.post("/platform/announcements", status_code=201)
def platform_create_announcement(
    payload: AnnouncementInput, conn: DB, user: PlatformAdmin
) -> Response:
    ends_at = (
        datetime.now(timezone.utc) + timedelta(days=payload.days) if payload.days else None
    )
    try:
        with conn.transaction():
            platform_tools.create_announcement(
                conn, user.id, payload.message, payload.level, payload.company_id, ends_at
            )
    except platform.PlatformError as exc:
        raise HTTPException(exc.status, exc.detail) from exc
    return Response(status_code=201)


@router.post("/platform/announcements/{announcement_id}/end", status_code=204)
def platform_end_announcement(announcement_id: UUID, conn: DB, user: PlatformAdmin) -> Response:
    try:
        with conn.transaction():
            platform_tools.end_announcement(conn, user.id, announcement_id)
    except platform.PlatformError as exc:
        raise HTTPException(exc.status, exc.detail) from exc
    return Response(status_code=204)


@router.get("/platform/signups")
def platform_signups(
    conn: DB,
    user: PlatformAdmin,
    status: Literal["pending", "approved", "rejected"] = "pending",
) -> list[dict]:
    with conn.transaction():
        return signups.listing(conn, status)


class SignupApproval(Payload):
    company: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""


@router.post("/platform/signups/{request_id}/approve")
def platform_approve_signup(
    request_id: UUID, payload: SignupApproval, request: Request, conn: DB, user: PlatformAdmin
) -> dict:
    mail = signups.welcome_mail()
    base_url = mail.public_url if mail is not None else public_base(request)
    try:
        with conn.transaction():
            approved = signups.approve(conn, user.id, request_id, payload.company, base_url)
    except signups.SignupError as exc:
        raise HTTPException(exc.status, exc.detail) from exc
    conn.commit()  # O convite precisa existir antes de enviar um link que já pode ser aberto.
    emailed = mail is not None and signups.send_welcome(mail, approved)
    return {**approved, "emailed": emailed}


@router.post("/platform/signups/{request_id}/reject", status_code=204)
def platform_reject_signup(request_id: UUID, conn: DB, user: PlatformAdmin) -> Response:
    try:
        with conn.transaction():
            signups.reject(conn, user.id, request_id)
    except signups.SignupError as exc:
        raise HTTPException(exc.status, exc.detail) from exc
    return Response(status_code=204)


class CompanyChange(Payload):
    monthly_credits: Annotated[int, Field(ge=0, le=10_000_000)] | None = None
    suspended: bool | None = None
    plan: enterprise.PlanId | None = None
    extra_bots: Annotated[int, Field(ge=0, le=100_000)] | None = None
    extra_seats: Annotated[int, Field(ge=0, le=100_000)] | None = None
    extra_machines: Annotated[int, Field(ge=0, le=1_000)] | None = None
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ] | None = None
    notes: Annotated[str, StringConstraints(max_length=4000)] | None = None


@router.post("/platform/companies/{company_id}", status_code=204)
def platform_company(
    company_id: UUID, payload: CompanyChange, conn: DB, user: PlatformAdmin
) -> Response:
    try:
        platform.update_company(
            conn, user.id, company_id, payload.monthly_credits, payload.suspended,
            plan=payload.plan, extra_bots=payload.extra_bots,
            extra_seats=payload.extra_seats, extra_machines=payload.extra_machines,
        )
        if payload.name is not None or payload.notes is not None:
            with conn.transaction():
                platform_tools.update_details(
                    conn, user.id, company_id, payload.name, payload.notes
                )
    except platform.PlatformError as exc:
        raise HTTPException(exc.status, exc.detail) from exc
    return Response(status_code=204)


@router.delete("/platform/companies/{company_id}", status_code=204)
def platform_company_delete(
    company_id: UUID, conn: DB, user: PlatformAdmin,
) -> Response:
    if company_id == user.company_id and not user.company_access:
        raise HTTPException(409, "Você não pode remover a empresa da sua própria conta por aqui.")
    try:
        platform_tools.delete_company(conn, user.id, company_id)
    except platform.PlatformError as exc:
        raise HTTPException(exc.status, exc.detail) from exc
    return Response(status_code=204)


class GrantInput(Payload):
    credits: Annotated[int, Field(ge=1, le=1_000_000)]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""


@router.post("/platform/companies/{company_id}/grant", status_code=201)
def platform_grant(
    company_id: UUID, payload: GrantInput, conn: DB, user: PlatformAdmin
) -> dict:
    try:
        return platform.grant_credits(conn, user.id, company_id, payload.credits, payload.note)
    except platform.PlatformError as exc:
        raise HTTPException(exc.status, exc.detail) from exc


class UserChange(Payload):
    enabled: bool | None = None
    role: Role | None = None
    platform_admin: bool | None = None


@router.post("/platform/users/{user_id}", status_code=204)
def platform_user(user_id: UUID, payload: UserChange, conn: DB, user: PlatformAdmin) -> Response:
    try:
        platform.update_user(
            conn, user.id, user_id, payload.enabled, payload.role, payload.platform_admin
        )
    except platform.PlatformError as exc:
        raise HTTPException(exc.status, exc.detail) from exc
    return Response(status_code=204)


@router.get("/chat")
def chat(
    conn: DB,
    user: CurrentUser,
    before: Annotated[int | None, Query(gt=0, lt=2**63)] = None,
    bot_id: UUID | None = None,
) -> list[dict]:
    return conn.execute(
        """SELECT recent.*, p.id AS proposal_id, p.action, p.run_at, t.id AS task_id,
                  a.id AS approval_id, a.status AS approval_status
           FROM (
               SELECT m.id, m.role, m.content, m.bot_name, m.created_at, m.kind, m.payload
               FROM messages m
               JOIN conversations c ON c.id = m.conversation_id
               WHERE c.company_id = %s AND c.user_id = %s
                   AND c.bot_id IS NOT DISTINCT FROM %s::uuid
                   AND m.id > c.cleared_through_message_id
                   AND (%s::bigint IS NULL OR m.id < %s)
               ORDER BY m.id DESC LIMIT 50
           ) recent
           LEFT JOIN proposals p ON p.message_id = recent.id AND p.dismissed_at IS NULL
           LEFT JOIN tasks t ON t.proposal_id = p.id
           LEFT JOIN approvals a ON a.message_id = recent.id
           ORDER BY recent.id""",
        (user.company_id, user.id, bot_id, before, before),
    ).fetchall()


def _compact_conversation(
    conn: Connection, user: User, conversation_id: UUID, *, require_idle: bool,
) -> dict:
    """Compacta o histórico da conversa: resume com o modelo, avança o corte e guarda a base.

    Aprovações pendentes não são compactadas (o corte para antes da primeira), para nenhum
    cartão ficar órfão atrás do resumo. Fatos duradouros viram memória automática.
    """
    owner = IntegrationOwner(user.company_id, user.id)
    with conn.transaction():
        conv = conn.execute(
            """SELECT c.bot_id, c.cleared_through_message_id,
                      COALESCE(c.busy_since > clock_timestamp() - interval '5 minutes', false) AS busy,
                      b.model_tier, b.name AS bot_name
               FROM conversations c LEFT JOIN bots b ON b.id = c.bot_id
               WHERE c.id = %s AND c.company_id = %s AND c.user_id = %s
               FOR NO KEY UPDATE OF c""",
            (conversation_id, user.company_id, user.id),
        ).fetchone()
        if conv is None:
            raise HTTPException(404, "Conversa não encontrada.")
        if conv["busy"]:
            if require_idle:
                raise HTTPException(409, "Aguarde a resposta terminar para compactar o contexto.")
            return {"compacted": False, "reason": "busy"}
        cutoff = conv["cleared_through_message_id"]
        pending_cap = conn.execute(
            """SELECT MIN(message_id) AS cap FROM approvals
               WHERE conversation_id = %s AND status = 'pending'""",
            (conversation_id,),
        ).fetchone()["cap"]
        max_row = conn.execute(
            """SELECT MAX(id) AS max_id FROM messages
               WHERE conversation_id = %s AND id > %s AND (%s::bigint IS NULL OR id < %s)""",
            (conversation_id, cutoff, pending_cap, pending_cap),
        ).fetchone()
        max_id = max_row["max_id"] if max_row else None
        if max_id is None:
            return {"compacted": False, "reason": "empty"}
        rows = conn.execute(
            """SELECT role, content, bot_name FROM messages
               WHERE conversation_id = %s AND id > %s AND id <= %s
                 AND kind IN ('text', 'result', 'alert', 'status')
               ORDER BY id LIMIT 400""",
            (conversation_id, cutoff, max_id),
        ).fetchall()
        integration = active_integration(conn, owner)
        tier = conv["model_tier"] or "equilibrado"
        conv_bot_id = conv["bot_id"]
        bot_name = conv["bot_name"] or HANNI_NAME
    if not rows:
        return {"compacted": False, "reason": "empty"}
    transcript = chat_history.compact_transcript([dict(row) for row in rows])
    build, byok = workspace_provider(owner, integration, user.allow_external_ai)
    meter = credits.Meter(conn, user.company_id, user.id, byok)
    with usage.recording() as calls:
        try:
            with meter.reserve(tier) as plan:
                summary = build(plan.tier).complete(
                    chat_history.COMPACT_PROMPT, transcript, kind="compact",
                )
                meter.charge(
                    plan, credits.credits_for(plan.tier, calls, credits.TYPICAL_SUGGEST),
                    conv_bot_id, "compact",
                )
        except credits.LimitReached as exc:
            raise HTTPException(402, str(exc)) from exc
        except ProviderError as exc:
            raise HTTPException(502, str(exc)) from exc
        finally:
            if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                conn.rollback()
            with conn.transaction():
                usage.save(conn, user.company_id, user.id, conv_bot_id, calls)
    summary = summary.strip()[:20_000]
    if not summary:
        raise HTTPException(502, "A compactação não devolveu um resumo.")
    with conn.transaction():
        locked = conn.execute(
            "SELECT cleared_through_message_id FROM conversations WHERE id = %s FOR UPDATE",
            (conversation_id,),
        ).fetchone()
        if locked is None or locked["cleared_through_message_id"] != cutoff:
            return {"compacted": False, "reason": "changed"}
        conn.execute(
            """UPDATE conversations SET context_summary = %s, context_summary_through = %s,
                   cleared_through_message_id = GREATEST(cleared_through_message_id, %s),
                   context_cleared_at = clock_timestamp()
               WHERE id = %s""",
            (summary, max_id, max_id, conversation_id),
        )
        post(conn, conversation_id,
             f"Contexto compactado: {len(rows)} mensagens resumidas. Seguimos daqui.",
             bot_name, "status")
        for fact in chat_history.durable_facts(summary):
            memory.remember(conn, user.company_id, user.id, "compactação", fact)
    return {"compacted": True, "messages": len(rows), "through": int(max_id)}


def _maybe_auto_compact(conn: Connection, user: User, bot_id: UUID | None) -> None:
    """Ao passar de ~95% do orçamento, compacta antes do turno em vez de deixar estourar."""
    try:
        with conn.transaction():
            conversation_id = conversation_for(conn, user, bot_id)
            docs = memory.load_docs(conn, user.company_id, user.id)
            limit, chars = memory.parse_context_limits(docs.get("context", ""))
            row = conn.execute(
                "SELECT cleared_through_message_id FROM conversations WHERE id = %s",
                (conversation_id,),
            ).fetchone()
            cutoff = row["cleared_through_message_id"] if row else 0
            size = chat_history.chat_sizes(conn, conversation_id, cutoff, limit, chars)
        if size.chars_used >= 0.95 * chars or size.used >= limit:
            _compact_conversation(conn, user, conversation_id, require_idle=False)
    except Exception:
        logger.exception("Compactação automática de contexto falhou")


class MoveConversation(Payload):
    from_bot_id: BotId
    to_bot_id: BotId


@router.post("/conversations/move")
def move_conversation(payload: MoveConversation, conn: DB, user: CurrentUser) -> dict:
    """Move a conversa (histórico, rotinas, vigias, aprovações) para outro Zaibot.

    As mensagens passam a morar na conversa do destino, em ordem; rotinas e
    vigias que postavam na origem passam a postar no destino. O destino mantém
    o próprio resumo de contexto (o da origem vai junto se o destino estava vazio).
    """
    if payload.from_bot_id == payload.to_bot_id:
        raise HTTPException(422, "Escolha outro Zaibot para mover a conversa.")
    owned_bot(conn, user, payload.from_bot_id)
    owned_bot(conn, user, payload.to_bot_id)
    with conn.transaction():
        source_id = conversation_for(conn, user, payload.from_bot_id)
        target_id = conversation_for(conn, user, payload.to_bot_id)
        rows = conn.execute(
            """SELECT id, busy_since, cleared_through_message_id, context_summary
               FROM conversations WHERE id IN (%s, %s) ORDER BY id FOR UPDATE""",
            (source_id, target_id),
        ).fetchall()
        by_id = {row["id"]: row for row in rows}
        source = by_id[source_id]
        if source["busy_since"] is not None:
            raise HTTPException(409, "A conversa de origem está trabalhando. Aguarde terminar e tente de novo.")
        unfinished = conn.execute(
            "SELECT count(*) AS n FROM agent_jobs WHERE conversation_id = %s AND state <> 'finished'",
            (source_id,),
        ).fetchone()
        if unfinished and unfinished["n"]:
            raise HTTPException(409, "Há uma tarefa em andamento nessa conversa. Aguarde terminar e tente de novo.")
        moved = conn.execute(
            "SELECT count(*) AS n FROM messages WHERE conversation_id = %s", (source_id,),
        ).fetchone()
        moved_count = int(moved["n"]) if moved else 0
        target_empty = not (conn.execute(
            "SELECT 1 FROM messages WHERE conversation_id = %s LIMIT 1", (target_id,),
        ).fetchone())
        # Toda tabela com FK para conversations (messages, approvals, routines,
        # agent_jobs, watches, approval_rules...) troca de conversa; bot_memories
        # guarda o id sem FK, então entra na lista na mão.
        tables = {
            row["table_name"] for row in conn.execute(
                """SELECT DISTINCT kcu.table_name FROM information_schema.table_constraints tc
                   JOIN information_schema.key_column_usage kcu
                     ON tc.constraint_name = kcu.constraint_name
                    AND tc.constraint_schema = kcu.constraint_schema
                   JOIN information_schema.constraint_column_usage ccu
                     ON ccu.constraint_name = tc.constraint_name
                    AND ccu.constraint_schema = tc.constraint_schema
                   WHERE tc.constraint_type = 'FOREIGN KEY'
                     AND ccu.table_name = 'conversations' AND kcu.column_name = 'conversation_id'""",
            ).fetchall()
        } | {"bot_memories"}
        for table in sorted(tables):
            if not re.fullmatch(r"[a-z_][a-z0-9_]*", table):
                continue
            conn.execute(
                f'UPDATE "{table}" SET conversation_id = %s WHERE conversation_id = %s',
                (target_id, source_id),
            )
        if target_empty:
            conn.execute(
                """UPDATE conversations SET context_summary = %s,
                       cleared_through_message_id = %s WHERE id = %s""",
                (source["context_summary"], source["cleared_through_message_id"], target_id),
            )
        else:
            conn.execute(
                """UPDATE conversations SET cleared_through_message_id = LEAST(
                       cleared_through_message_id, %s) WHERE id = %s""",
                (source["cleared_through_message_id"], target_id),
            )
        conn.execute("DELETE FROM conversations WHERE id = %s", (source_id,))
    return {"conversation_id": str(target_id), "messages": moved_count}


@router.post("/chat")
def send_message(payload: Message, conn: DB, user: CurrentUser) -> Response:
    stopped_browsers: list[tuple[UUID, int]] = []
    owner = IntegrationOwner(user.company_id, user.id)
    # A autenticação abriu uma transação de leitura. Sem encerrá-la, o bloco abaixo
    # vira um savepoint e o rollback de segurança no fim do turno apaga a mensagem.
    conn.commit()
    _maybe_auto_compact(conn, user, payload.bot_id)
    with conn.transaction():
        if payload.edit_id is not None and payload.web_search_offer is not None:
            raise HTTPException(422, "Escolha editar a mensagem ou usar a sugestão de busca.")
        original = None
        if payload.web_search_offer is not None:
            original = conn.execute(
                """SELECT source.content, source.payload FROM messages offer
                   JOIN conversations c ON c.id = offer.conversation_id
                   JOIN messages source ON source.conversation_id = c.id
                       AND source.id::text = offer.payload->>'web_search_message_id'
                   WHERE offer.id = %s AND offer.role = 'assistant' AND source.role = 'user'
                       AND offer.payload->>'web_search_used' IS DISTINCT FROM 'true'
                       AND c.company_id = %s AND c.user_id = %s AND c.bot_id IS NOT DISTINCT FROM %s::uuid
                       AND source.id > c.cancelled_through_message_id
                   FOR NO KEY UPDATE OF c""",
                (payload.web_search_offer, user.company_id, user.id, payload.bot_id),
            ).fetchone()
            if original is None:
                raise HTTPException(404, "Esta sugestão de busca não está disponível nesta conversa.")
            payload = payload.model_copy(update={
                "content": original["content"], "search_web": True, "deep_research": False,
            })
        elif payload.edit_id is not None:
            original = conn.execute(
                """SELECT m.payload FROM messages m JOIN conversations c ON c.id = m.conversation_id
                   WHERE m.id = %s AND m.role = 'user' AND c.company_id = %s AND c.user_id = %s
                     AND c.bot_id IS NOT DISTINCT FROM %s::uuid
                     AND m.id > c.cleared_through_message_id
                   FOR NO KEY UPDATE OF c""",
                (payload.edit_id, user.company_id, user.id, payload.bot_id),
            ).fetchone()
            if original is None:
                raise HTTPException(404, "Mensagem não encontrada nesta conversa.")
        if original is not None:
            data = original["payload"] or {}
            plugin_names = data.get("plugins", [])
            payload = payload.model_copy(update={
                "attachment_ids": [UUID(item["id"]) for item in data.get("attachments", [])],
                "plugins": [app.id for app in browser.APPS if app.name in plugin_names],
                "agent": bool(data.get("agent")),
                "bot_ids": [UUID(bot_id) for bot_id in data.get("bot_ids", [])],
                "source": None,
            })
        if len(set(payload.bot_ids)) != len(payload.bot_ids):
            raise HTTPException(422, "Selecione cada bot apenas uma vez.")
        if not payload.content and not payload.attachment_ids:
            raise HTTPException(422, "Escreva uma mensagem ou anexe um arquivo.")
        if (payload.search_web or payload.deep_research) and not payload.content:
            raise HTTPException(422, "Escreva o que quer pesquisar na web.")
        if any(plugin not in APP_URLS for plugin in payload.plugins):
            raise HTTPException(422, "Plugin desconhecido.")
        plugins = [
            Plugin(id=app.id, name=app.name, url=app.url)
            for app in browser.APPS
            if app.id in payload.plugins
        ]
        if payload.bot_id is not None:
            if payload.bot_ids:
                raise HTTPException(422, "Envie bot_id ou bot_ids, não os dois.")
            payload = payload.model_copy(update={"bot_ids": [payload.bot_id]})
            # bot_ids recebe o dono da conversa; as menções podem trocar quem responde.

        integration = active_integration(conn, owner)
        rows = conn.execute(
            """SELECT id, name, instructions, focus, tone, model_tier, skills FROM bots
               WHERE company_id = %s AND user_id = %s ORDER BY created_at, id""",
            (user.company_id, user.id),
        ).fetchall()
        team = {
            row["id"]: _with_bot_systems(
                conn, row["id"], user.id,
                BotProfile(**{k: v for k, v in row.items() if k != "id"}).with_skills())
            for row in rows
        }
        roster: list[tuple[str, BotProfile | None]] = [(HANNI_NAME, None)]
        roster += [(bot.name, bot) for bot in team.values()]
        if any(bot_id not in team for bot_id in payload.bot_ids):
            raise HTTPException(404, "Um dos bots selecionados não foi encontrado.")
        # Quem responde: os bots citados com @Nome; sem citação, o dono da conversa.
        bots: list[BotProfile | None] = [team[bot_id] for bot_id in payload.bot_ids]
        if payload.bot_id is not None:
            bots = mentioned(payload.content, roster) or bots
        elif not bots:
            bots = mentioned(payload.content, roster) or [None]
        conversation_id = conversation_for(conn, user, payload.bot_id)
        conversation = conn.execute(
            """SELECT cleared_through_message_id, context_cleared_at, context_summary
               FROM conversations WHERE id = %s FOR NO KEY UPDATE""",
            (conversation_id,),
        ).fetchone()
        assert conversation is not None
        cutoff = conversation["cleared_through_message_id"]
        cleared_at = conversation["context_cleared_at"]
        context_summary = conversation["context_summary"] or ""
        docs = memory.load_docs(conn, user.company_id, user.id)
        hist_limit, hist_chars = memory.parse_context_limits(docs.get("context", ""))
        history = conn.execute(
            """SELECT role, content, bot_name FROM messages WHERE conversation_id = %s AND id > %s
               AND (%s::bigint IS NULL OR id <> %s)
               ORDER BY id DESC LIMIT %s""",
            (conversation_id, cutoff, payload.edit_id, payload.edit_id, hist_limit),
        ).fetchall()
        memories = memory.load(conn, user.company_id, user.id, query=payload.content, since=cleared_at)
        related_chats = chat_history.related_chats(
            conn, user.company_id, user.id, conversation_id, payload.content, since=cleared_at,
        )
        checks = conn.execute(
            """SELECT checked_at, missing FROM tool_results WHERE conversation_id = %s
               AND checked_at >= COALESCE(%s::timestamptz, '-infinity')
               ORDER BY checked_at DESC, id DESC LIMIT 3""",
            (conversation_id, cleared_at),
        ).fetchall()
        try:
            files = attachments.owned(conn, user.company_id, user.id, payload.attachment_ids)
        except attachments.AttachmentError as exc:
            raise HTTPException(404, str(exc)) from exc
        # Antes de gravar a mensagem nova: os anexos dela já vão em attachments.
        recent = attachments.recent_files(conn, user.company_id, user.id, conversation_id, after_message_id=cutoff)
        extras: dict = {}
        if files:
            extras["attachments"] = attachments.public(files)
        if plugins:
            extras["plugins"] = [plugin.name for plugin in plugins]
        if payload.agent:
            extras["agent"] = True
        if payload.source == "voice":
            extras["source"] = "voice"
        if payload.bot_id is None and payload.bot_ids:
            extras["bot_ids"] = [str(bot_id) for bot_id in payload.bot_ids]
        if user.space:
            extras["author"] = user.name
        if payload.edit_id is not None:
            stopped_browsers = cancel_chat_work(conn, user, conversation_id, payload.bot_id)
            extras["edited"] = True
        message_id = append_message(conn, conversation_id, "user", payload.content, payload=extras or None)
        if payload.web_search_offer is not None:
            used = conn.execute(
                """UPDATE messages SET payload = payload || '{"web_search_used": true}'::jsonb
                   WHERE id = %s AND payload->>'web_search_used' IS DISTINCT FROM 'true' RETURNING id""",
                (payload.web_search_offer,),
            ).fetchone()
            if used is None:
                raise HTTPException(404, "Esta sugestão de busca já foi usada.")
        chat_turn = ChatTurn(conversation_id, message_id)
        set_busy(conn, user, conversation_id, payload.bot_id, True, message_id)
    for bot_id, run_id in stopped_browsers:
        browser.stop_run(bot_id, run_id)
    file_texts, images = attachments.for_context(files)
    plan_route = route_turn(payload.content, history, len(file_texts), len(images))

    context = ChatContext(
        history=chat_history.messages(history, hist_limit, hist_chars),
        agent_doc=docs.get("agents", ""),
        memory_doc=memory.curated(docs),
        context_summary=context_summary,
        related_chats=related_chats,
        recent_checks=[saved_check(**row) for row in checks],
        message=payload.content or "Veja os anexos.",
        team_focuses=[bot.focus for bot in bots if bot],
        is_primary=bots == [None],
        team=[Teammate(name=name, focus=bot.focus if bot else "guide") for name, bot in roster],
        attachments=file_texts,
        recent_files=recent,
        images=images,
        sandbox_files=attachments.for_sandbox(files),
        plugins=plugins,
        agent_mode=payload.agent,
        memories=memories,
        think=payload.thinking or plan_route.think,
        think_requested=payload.thinking,
        search_requested=payload.search_web,
        research_requested=payload.deep_research,
        tier=None if payload.thinking or payload.search_web or payload.deep_research else plan_route.tier,
    )

    def turn(conn: Connection) -> str | None:
        """O turno dos bots. Devolve o erro do provedor de IA, se houver (já postado no chat)."""
        bot_ids = {id(bot): bot_id for bot_id, bot in team.items()}
        steps = StepNotifier(user, chat_turn, payload.bot_id)
        steps.start()
        with trace.following(), usage.recording() as calls:
            try:
                build, byok = workspace_provider(owner, integration, user.allow_external_ai)
                meter = credits.Meter(conn, user.company_id, user.id, byok)
                # Dentro de uma transação própria: um SELECT solto abriria uma transação implícita e o
                # rollback do finally apagaria as respostas que o turno salvou.
                with conn.transaction():
                    guide = conn.execute("SELECT guide_tier FROM users WHERE id = %s", (user.id,)).fetchone()
                billing = credits.TurnBilling(meter, build, calls, bot_ids,
                                              guide_tier=guide["guide_tier"] if guide else credits.GUIDE_TIER)

                def on_browse(bot: BotProfile, decision: Browse, card_id: int, steps: int) -> None:
                    jobs.queue_browse(
                        conn, meter, conversation_id, card_id, bot_ids[id(bot)], bot, decision,
                        context, steps, payload.attachment_ids, chat_turn=chat_turn,
                        read_only=isinstance(decision, BrowserFallback),
                    )

                def on_delegate(sender: BotProfile | None, decision: Delegate) -> bool:
                    target = next(
                        ((bot_id, bot) for bot_id, bot in team.items()
                         if bot.name.casefold() == decision.teammate.casefold() and bot is not sender),
                        None,
                    )
                    if target is None:
                        return False
                    jobs.propose(conn, conversation_id, target[0], target[1].name,
                                 decision.task, sender.name if sender else HANNI_NAME)
                    return True

                run_turn(
                    conn,
                    user.company_id,
                    conversation_id,
                    context,
                    bots,
                    None,
                    roster,
                    on_browse,
                    billing,
                    on_delegate,
                    jobs.chat_tools(
                        conn, IntegrationOwner(user.company_id, user.id), user.allow_external_ai,
                        conversation_id, bot_ids, chat_turn=chat_turn,
                    ),
                    memory_hooks(
                        conn, user.company_id, user.id, context,
                        conversation_id=conversation_id, since=cleared_at,
                    ),
                    steps,
                    steps.delta,
                    chat_turn=chat_turn,
                )
                # Consultas durante o turno podem abrir uma transação implícita; nela
                # também ficam os cards e jobs produzidos pelo bot.
                conn.commit()
            except TurnCancelled:
                return None
            except ProviderError as exc:
                return str(exc)
            finally:
                steps.close()
                if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                    conn.rollback()
                with conn.transaction():
                    usage.save(conn, user.company_id, user.id, payload.bot_id, calls)
                    set_busy(conn, user, conversation_id, payload.bot_id, False, message_id)
        return None

    if chat_background():
        # Em segundo plano: a resposta continua mesmo se a pessoa fechar a janela ou o celular
        # derrubar a conexão. O chat acompanha pelo /api/events e por /api/chat/state.
        CHAT_TURNS.submit(background_turn, turn, user, chat_turn, payload.bot_id)
        return Response(status_code=202)
    error = turn(conn)
    if error is not None:
        return JSONResponse(status_code=502, content={"detail": error})
    return Response(status_code=204)


@router.post("/agui/{bot_id}")
def agui_run(
    bot_id: UUID, payload: agui.RunAgentInput, conn: DB, user: CurrentUser,
) -> StreamingResponse:
    """AG-UI: um agente externo roda um turno deste bot e recebe os eventos em SSE.

    O turno é o mesmo do chat (ferramentas, aprovações, memória, créditos);
    quem chama por fora ouve RUN_STARTED → TEXT_MESSAGE_*/TOOL_CALL_* → RUN_FINISHED.
    """
    content = ""
    for message in reversed(payload.messages):
        if message.role == "user":
            content = message.text().strip()
            break
    if not content:
        raise HTTPException(422, "Envie ao menos uma mensagem do usuário.")
    owner = IntegrationOwner(user.company_id, user.id)
    integration = active_integration(conn, owner)
    rows = conn.execute(
        """SELECT id, name, instructions, focus, tone, model_tier, skills FROM bots
           WHERE company_id = %s AND user_id = %s ORDER BY created_at, id""",
        (user.company_id, user.id),
    ).fetchall()
    team = {
        row["id"]: _with_bot_systems(
            conn, row["id"], user.id,
            BotProfile(**{k: v for k, v in row.items() if k != "id"}).with_skills())
        for row in rows
    }
    profile = team.get(bot_id)
    if profile is None:
        raise HTTPException(404, "Bot não encontrado.")
    roster: list[tuple[str, BotProfile | None]] = [(HANNI_NAME, None)]
    roster += [(bot.name, bot) for bot in team.values()]
    conversation_id = conversation_for(conn, user, bot_id)
    conversation = conn.execute(
        """SELECT cleared_through_message_id, context_cleared_at, context_summary
           FROM conversations WHERE id = %s FOR NO KEY UPDATE""",
        (conversation_id,),
    ).fetchone()
    assert conversation is not None
    cutoff = conversation["cleared_through_message_id"]
    cleared_at = conversation["context_cleared_at"]
    docs = memory.load_docs(conn, user.company_id, user.id)
    hist_limit, hist_chars = memory.parse_context_limits(docs.get("context", ""))
    history = conn.execute(
        """SELECT role, content, bot_name FROM messages WHERE conversation_id = %s AND id > %s
           ORDER BY id DESC LIMIT %s""",
        (conversation_id, cutoff, hist_limit),
    ).fetchall()
    memories = memory.load(conn, user.company_id, user.id, query=content, since=cleared_at)
    related_chats = chat_history.related_chats(
        conn, user.company_id, user.id, conversation_id, content, since=cleared_at,
    )
    checks = conn.execute(
        """SELECT checked_at, missing FROM tool_results WHERE conversation_id = %s
           AND checked_at >= COALESCE(%s::timestamptz, '-infinity')
           ORDER BY checked_at DESC, id DESC LIMIT 3""",
        (conversation_id, cleared_at),
    ).fetchall()
    recent = attachments.recent_files(
        conn, user.company_id, user.id, conversation_id, after_message_id=cutoff)
    message_id = append_message(conn, conversation_id, "user", content)
    chat_turn = ChatTurn(conversation_id, message_id)
    set_busy(conn, user, conversation_id, bot_id, True, message_id)
    context = ChatContext(
        history=chat_history.messages(history, hist_limit, hist_chars),
        agent_doc=docs.get("agents", ""),
        memory_doc=memory.curated(docs),
        context_summary=conversation["context_summary"] or "",
        related_chats=related_chats,
        recent_checks=[saved_check(**row) for row in checks],
        message=content,
        team_focuses=[profile.focus],
        team=[Teammate(name=name, focus=bot.focus if bot else "guide") for name, bot in roster],
        recent_files=recent,
        memories=memories,
    )
    run_id = payload.run_id or agui.new_run_id()
    thread_id = payload.thread_id or str(conversation_id)
    events: queue.Queue[dict | None] = queue.Queue()
    bot_ids = {id(profile): bot_id}
    # O produtor usa outra conexão. Publique o turno e solte a trava antes
    # de iniciar a thread, sem depender do encerramento da resposta SSE.
    conn.commit()

    def produce() -> None:
        text_message_id = f"msg-{run_id}"
        state: dict[str, Any] = {"open": False, "streamed": "", "tool": None,
                                 "steps": 0, "error": None, "final": None}

        def emit(event: dict) -> None:
            events.put(event)

        def close_tool() -> None:
            if state["tool"]:
                emit(agui.tool_end(state["tool"]))
                state["tool"] = None

        def on_delta(text: str) -> None:
            notifier.delta(text)
            if not text:
                return
            if not state["open"]:
                emit(agui.text_start(text_message_id))
                state["open"] = True
            state["streamed"] += text
            emit(agui.text_content(text_message_id, text))

        def on_step(_bot: BotProfile | None, label: str) -> None:
            notifier(_bot, label)
            close_tool()
            state["steps"] += 1
            tool_id = f"step-{state['steps']}"
            emit(agui.tool_start(tool_id, label.rstrip("…").strip(), text_message_id))
            state["tool"] = tool_id

        emit(agui.run_started(thread_id, run_id))
        try:
            with connect() as tconn:
                notifier = StepNotifier(user, chat_turn, bot_id)
                calls = []
                notifier.start()
                try:
                    with tconn.transaction():
                        guide = tconn.execute(
                            "SELECT guide_tier FROM users WHERE id = %s", (user.id,)).fetchone()
                    with trace.following(), usage.recording() as calls:
                        build, byok = workspace_provider(owner, integration, user.allow_external_ai)
                        meter = credits.Meter(tconn, user.company_id, user.id, byok)
                        billing = credits.TurnBilling(
                            meter, build, calls, bot_ids,
                            guide_tier=guide["guide_tier"] if guide else credits.GUIDE_TIER)

                        def on_browse(bot: BotProfile, decision: Browse, card_id: int, steps_: int) -> None:
                            jobs.queue_browse(
                                tconn, meter, conversation_id, card_id, bot_ids[id(bot)], bot, decision,
                                context, steps_, [], chat_turn=chat_turn,
                                read_only=isinstance(decision, BrowserFallback),
                            )

                        def on_delegate(sender: BotProfile | None, decision: Delegate) -> bool:
                            target = next(
                                ((target_id, bot) for target_id, bot in team.items()
                                 if bot.name.casefold() == decision.teammate.casefold()
                                 and bot is not sender),
                                None,
                            )
                            if target is None:
                                return False
                            jobs.propose(tconn, conversation_id, target[0], target[1].name,
                                         decision.task, sender.name if sender else HANNI_NAME)
                            return True

                        run_turn(
                            tconn, user.company_id, conversation_id, context, [profile], None,
                            roster, on_browse, billing, on_delegate,
                            jobs.chat_tools(
                                tconn, owner, user.allow_external_ai, conversation_id, bot_ids,
                                chat_turn=chat_turn,
                            ),
                            memory_hooks(
                                tconn, user.company_id, user.id, context,
                                conversation_id=conversation_id, since=cleared_at,
                            ),
                            on_step, on_delta, chat_turn=chat_turn,
                        )
                        tconn.commit()
                        final = tconn.execute(
                            """SELECT content FROM messages WHERE conversation_id = %s AND id > %s
                               AND role = 'assistant' AND kind = 'text'
                               ORDER BY id DESC LIMIT 1""",
                            (conversation_id, message_id),
                        ).fetchone()
                        state["final"] = str(final["content"]) if final else None
                except TurnCancelled:
                    state["error"] = "O turno foi cancelado."
                except ProviderError as exc:
                    state["error"] = str(exc)
                finally:
                    notifier.close()
                    if tconn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                        tconn.rollback()
                    with tconn.transaction():
                        usage.save(tconn, user.company_id, user.id, bot_id, calls)
                        set_busy(tconn, user, conversation_id, bot_id, False, message_id)
        except Exception:
            logger.exception("O turno AG-UI falhou.")
            state["error"] = state["error"] or "Falha interna ao executar o turno."
        close_tool()
        final_text = state["final"] or ""
        streamed = str(state["streamed"])
        remainder = final_text[len(streamed):] if final_text.startswith(streamed) else (
            final_text if not streamed else "")
        if remainder or final_text:
            if not state["open"]:
                emit(agui.text_start(text_message_id))
                state["open"] = True
            if remainder:
                emit(agui.text_content(text_message_id, remainder))
        if state["open"]:
            emit(agui.text_end(text_message_id))
        if state["error"]:
            emit(agui.run_error(str(state["error"])))
        else:
            emit(agui.run_finished(thread_id, run_id, final_text or streamed or None))
        events.put(None)

    threading.Thread(target=produce, name="agui-turn", daemon=True).start()

    def generate() -> Iterator[str]:
        while True:
            event = events.get()
            if event is None:
                return
            yield agui.sse(event)

    return StreamingResponse(
        generate(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# Turnos do chat rodando em segundo plano, cada um com a própria conexão ao banco.
CHAT_TURNS = ThreadPoolExecutor(
    max_workers=max(1, int(os.getenv("CHAT_WORKERS", "8") or 8)), thread_name_prefix="chat-turn"
)
# Sem batimento por este tempo, o bot deixa de aparecer como trabalhando (o processo caiu).
BUSY_WINDOW = "5 minutes"


def chat_background() -> bool:
    """CHAT_BACKGROUND=0 responde dentro da própria requisição (usado nos testes)."""
    return os.getenv("CHAT_BACKGROUND", "1").strip().lower() not in {"0", "false", "off"}


def background_turn(
    turn: Callable[[Connection], str | None], user: User, chat_turn: ChatTurn, bot_id: UUID | None
) -> None:
    try:
        with connect() as conn:
            turn(conn)
    except Exception:
        logger.exception("O turno do chat falhou em segundo plano.")
        # O turno não chegou a desligar o "trabalhando": desliga aqui para a tela não travar.
        with suppress(Exception), connect() as conn, conn.transaction():
            set_busy(conn, user, chat_turn.conversation_id, bot_id, False, chat_turn.message_id)


class StepNotifier:
    """Mostra ao vivo a etapa em que o bot está (Pensando…, Rodando código…). Usa uma conexão
    própria em autocommit: as do turno ficam dentro de transações e só avisariam no fim."""

    def __init__(self, user: User, chat_turn: ChatTurn, bot_id: UUID | None) -> None:
        self.user = user
        self.chat_turn = chat_turn
        self.bot_id = bot_id
        self.conn: Connection | None = None
        self.last = ""
        self.last_beat = 0.0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._watcher: threading.Thread | None = None
        now = time.monotonic()
        self.last_publish_at = now
        self.last_stage_at = now

    def _connection(self) -> Connection:
        if self.conn is None:
            self.conn = connect()
            self.conn.autocommit = True
            # O aviso usa uma conexão separada. Se o turno ainda segura o lock da
            # conversa, não bloqueie a própria resposta esperando o heartbeat.
            self.conn.execute("SET lock_timeout = '250ms'")
        return self.conn

    def publish(self, event: dict, heartbeat: bool) -> None:
        # A thread de lembrete publica junto com o turno: uma trava por vez na conexão.
        with self._lock:
            conn = self._connection()
            notify = json.dumps({
                **event, "user_id": str(self.user.id), "bot_id": str(self.bot_id) if self.bot_id else None,
            })
            predicate = "id = %s AND active_turn_message_id = %s AND busy_since IS NOT NULL"
            params = (self.chat_turn.conversation_id, self.chat_turn.message_id)
            if heartbeat:
                row = conn.execute(
                    f"""WITH current AS (UPDATE conversations SET busy_since = clock_timestamp()
                         WHERE {predicate} RETURNING 1)
                         SELECT pg_notify('dot_events', %s) FROM current""",
                    (*params, notify),
                ).fetchone()
            else:
                row = conn.execute(
                    f"SELECT pg_notify('dot_events', %s) FROM conversations WHERE {predicate} FOR SHARE",
                    (notify, *params),
                ).fetchone()
            if row is None:
                self.chat_turn.ensure(conn)
            self.last_publish_at = time.monotonic()

    def delta(self, text: str) -> None:
        """Trecho do reply escrito ao vivo: vai para a bolha de streaming no chat."""
        if not text:
            return
        try:
            now = time.monotonic()
            heartbeat = now - self.last_beat > 5
            if heartbeat:
                self.last_beat = now
            self.publish({"type": "delta", "text": text}, heartbeat)
        except psycopg.Error:
            logger.warning("Não consegui transmitir o trecho da resposta.", exc_info=True)

    def __call__(self, bot: BotProfile | None, text: str) -> None:
        if text == self.last:
            return
        self.last = text
        self.last_stage_at = time.monotonic()
        try:
            self.publish({"type": "busy", "busy": True, "step": text}, True)
        except psycopg.Error:
            logger.warning("Não consegui avisar a etapa do bot.", exc_info=True)

    def start(self) -> None:
        """Relógio do turno: etapa longa e quieta ganha lembrete com o tempo decorrido."""
        if self._watcher is None:
            self._watcher = threading.Thread(target=self._watch, name="step-reminder", daemon=True)
            self._watcher.start()

    def _watch(self) -> None:
        while not self._stop.wait(5):
            if not self.last:
                continue
            now = time.monotonic()
            if progress.due_for_reminder(self.last_publish_at, now):
                try:
                    self.publish({"type": "busy", "busy": True, "step": progress.reminder_text(
                        self.last, now - self.last_stage_at)}, True)
                except psycopg.Error:
                    logger.warning("Não consegui publicar o lembrete de progresso.", exc_info=True)

    def close(self) -> None:
        self._stop.set()
        if self._watcher is not None:
            self._watcher.join(timeout=2)
            self._watcher = None
        if self.conn is not None:
            with suppress(psycopg.Error):
                self.conn.close()
            self.conn = None


def set_busy(
    conn: Connection, user: User, conversation_id: UUID, bot_id: UUID | None, busy: bool,
    message_id: int | None = None,
) -> None:
    if busy:
        row = conn.execute(
            """UPDATE conversations SET busy_since = clock_timestamp(), active_turn_message_id = %s
               WHERE id = %s RETURNING id""",
            (message_id, conversation_id),
        ).fetchone()
    else:
        row = conn.execute(
            """UPDATE conversations SET busy_since = NULL WHERE id = %s
               AND (%s::bigint IS NULL OR active_turn_message_id = %s) RETURNING id""",
            (conversation_id, message_id, message_id),
        ).fetchone()
    if row is not None:
        conn.execute("SELECT pg_notify('dot_events', %s)", (json.dumps({
            "type": "busy", "user_id": str(user.id), "bot_id": str(bot_id) if bot_id else None, "busy": busy,
        }),))


def cancel_chat_work(
    conn: Connection, user: User, conversation_id: UUID, bot_id: UUID | None,
) -> list[tuple[UUID, int]]:
    conn.execute(
        """UPDATE conversations c SET cancelled_through_message_id = GREATEST(
               c.cancelled_through_message_id,
               COALESCE((SELECT MAX(m.id) FROM messages m WHERE m.conversation_id = c.id AND m.role = 'user'), 0)
           ) WHERE c.id = %s""",
        (conversation_id,),
    )
    running = jobs.cancel_chat_jobs(conn, conversation_id)
    set_busy(conn, user, conversation_id, bot_id, False)
    return running


@router.post("/chat/stop", status_code=204)
def stop_chat(payload: ReadInput, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        conversation = conn.execute(
            """SELECT id FROM conversations WHERE company_id = %s AND user_id = %s
               AND bot_id IS NOT DISTINCT FROM %s::uuid FOR NO KEY UPDATE""",
            (user.company_id, user.id, payload.bot_id),
        ).fetchone()
        running = cancel_chat_work(conn, user, conversation["id"], payload.bot_id) if conversation else []
    for bot_id, run_id in running:
        browser.stop_run(bot_id, run_id)
    return Response(status_code=204)


@router.post("/chat/clear")
def clear_chat(payload: ReadInput, conn: DB, user: CurrentUser) -> dict:
    """Descarta o contexto do chat e preserva as referências usadas por tarefas já criadas."""
    with conn.transaction():
        if payload.bot_id is not None:
            owned_bot(conn, user, payload.bot_id)
        conversation_id = conversation_for(conn, user, payload.bot_id)
        conn.execute("SELECT id FROM conversations WHERE id = %s FOR NO KEY UPDATE", (conversation_id,))
        running = cancel_chat_work(conn, user, conversation_id, payload.bot_id)
        row = conn.execute(
            """WITH latest AS (
                   SELECT COALESCE(MAX(id), 0) AS id FROM messages WHERE conversation_id = %s
               )
               UPDATE conversations SET context_cleared_at = clock_timestamp(), context_summary = '',
                   cleared_through_message_id = GREATEST(cleared_through_message_id, latest.id),
                   read_message_id = GREATEST(read_message_id, latest.id)
               FROM latest WHERE conversations.id = %s RETURNING cleared_through_message_id""",
            (conversation_id, conversation_id),
        ).fetchone()
        assert row is not None
        conn.execute(
            """UPDATE approvals SET status = 'rejected', decided_at = clock_timestamp(), payload = payload - 'resume'
               WHERE conversation_id = %s AND status = 'pending' AND message_id <= %s""",
            (conversation_id, row["cleared_through_message_id"]),
        )
    for bot_id, run_id in running:
        browser.stop_run(bot_id, run_id)
    with conn.transaction():
        hist_limit, hist_chars = memory.parse_context_limits(
            memory.load_docs(conn, user.company_id, user.id).get("context", ""),
        )
    return chat_history.HistorySize(0, 0, hist_limit, hist_chars).public(
        row["cleared_through_message_id"],
    )


@router.post("/chat/compact")
def compact_chat(payload: ReadInput, conn: DB, user: CurrentUser) -> dict:
    """Compacta o contexto: resume o histórico antigo e começa um contexto novo com a base."""
    conn.commit()
    with conn.transaction():
        if payload.bot_id is not None:
            owned_bot(conn, user, payload.bot_id)
        conversation_id = conversation_for(conn, user, payload.bot_id)
    result = _compact_conversation(conn, user, conversation_id, require_idle=True)
    with conn.transaction():
        docs = memory.load_docs(conn, user.company_id, user.id)
        hist_limit, hist_chars = memory.parse_context_limits(docs.get("context", ""))
        row = conn.execute(
            "SELECT cleared_through_message_id FROM conversations WHERE id = %s",
            (conversation_id,),
        ).fetchone()
        size = chat_history.chat_sizes(
            conn, conversation_id, row["cleared_through_message_id"], hist_limit, hist_chars,
        )
    return {**result, "context": size.public(row["cleared_through_message_id"])}


@router.get("/chat/state")
def chat_state(conn: DB, user: CurrentUser, bot_id: UUID | None = None) -> dict:
    """Se o bot ainda está respondendo nesta conversa. A tela consulta ao voltar para a janela,
    porque o aviso de fim pode ter chegado enquanto ela estava em segundo plano."""
    with conn.transaction():
        row = conn.execute(
            """SELECT id, COALESCE(busy_since > clock_timestamp() - %s::interval, false) AS busy,
                      EXISTS (SELECT 1 FROM agent_jobs j WHERE j.conversation_id = conversations.id
                              AND j.kind = 'browse' AND j.state <> 'finished') AS browsing,
                      cleared_through_message_id
               FROM conversations WHERE company_id = %s AND user_id = %s
                   AND bot_id IS NOT DISTINCT FROM %s::uuid
               ORDER BY created_at DESC LIMIT 1""",
            (BUSY_WINDOW, user.company_id, user.id, bot_id),
        ).fetchone()
        cutoff = row["cleared_through_message_id"] if row else 0
        hist_limit, hist_chars = memory.parse_context_limits(
            memory.load_docs(conn, user.company_id, user.id).get("context", ""),
        )
        size = (
            chat_history.chat_sizes(conn, row["id"], cutoff, hist_limit, hist_chars)
            if row else chat_history.HistorySize(0, 0, hist_limit, hist_chars)
        )
    return {
        "busy": bool(row and row["busy"]),
        **({"browsing": True} if row and row["browsing"] else {}),
        "context": size.public(cutoff),
    }


@router.post("/chat/read", status_code=204)
def mark_read(payload: ReadInput, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        conn.execute(
            """UPDATE conversations c SET read_message_id = COALESCE(
                   (SELECT max(m.id) FROM messages m WHERE m.conversation_id = c.id), 0)
               WHERE c.company_id = %s AND c.user_id = %s AND c.bot_id IS NOT DISTINCT FROM %s::uuid""",
            (user.company_id, user.id, payload.bot_id),
        )
    return Response(status_code=204)


class DelegationInput(Payload):
    bot_id: BotId | None = None
    target_id: BotId
    task: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1500)]


@router.post("/chat/delegate", status_code=201)
def propose_delegation(payload: DelegationInput, conn: DB, user: CurrentUser) -> dict:
    if payload.bot_id == payload.target_id:
        raise HTTPException(422, "Escolha outro bot para delegar a tarefa.")
    with conn.transaction():
        target = conn.execute(
            "SELECT name FROM bots WHERE id = %s AND company_id = %s AND user_id = %s",
            (payload.target_id, user.company_id, user.id),
        ).fetchone()
        if target is None:
            raise HTTPException(404, "Bot não encontrado.")
        if payload.bot_id is not None:
            owned_bot(conn, user, payload.bot_id)
        conversation_id = conversation_for(conn, user, payload.bot_id)
        return {"id": jobs.propose(
            conn, conversation_id, payload.target_id, target["name"], payload.task, "Você",
        )}


@router.post("/approvals/{approval_id}/decide")
def decide_approval(approval_id: UUID, payload: Decision, conn: DB, user: CurrentUser) -> dict:
    with conn.transaction():
        approval = conn.execute(
            """SELECT a.id, a.status, a.payload, a.conversation_id, a.action, a.message_id, b.name AS bot_name
               FROM approvals a JOIN conversations c ON c.id = a.conversation_id
               LEFT JOIN bots b ON b.id = c.bot_id
               WHERE a.id = %s AND c.company_id = %s AND c.user_id = %s
                   AND a.message_id > c.cleared_through_message_id
               FOR UPDATE OF a""",
            (approval_id, user.company_id, user.id),
        ).fetchone()
        if approval is None:
            raise HTTPException(404, "Aprovação não encontrada.")
        if approval["status"] != "pending":
            return {"id": approval_id, "status": approval["status"]}
        approved = payload.decision == "approve"
        if approved and payload.scope == "recipient" and not approval["payload"].get("recipient"):
            raise HTTPException(422, "Este pedido não tem um único contato. Aprove só desta vez.")
        conn.execute("UPDATE approvals SET decided_by = %s WHERE id = %s", (user.person_id or user.id, approval_id))
        if approval["action"] in access.ACTIONS:
            try:
                return {"id": approval_id, "status": access.decide(
                    conn, IntegrationOwner(user.company_id, user.id), approval, approved, payload.scope,
                    user.allow_external_ai)}
            except access.NeedsConnection as exc:
                return {"id": approval_id, "status": "pending", "connect": exc.product}
            except access.AccessError as exc:
                raise HTTPException(409, str(exc)) from exc
        status = "approved" if approved else "rejected"
        conn.execute(
            "UPDATE approvals SET status = %s, decided_at = clock_timestamp() WHERE id = %s",
            (status, approval_id),
        )
        if approval["action"] == "delegate":
            card_id = approval["message_id"]
            data = approval["payload"]
            if approved:
                target = UUID(data["bot_id"])
                owned_bot(conn, user, target)
                jobs.enqueue(conn, approval["conversation_id"], card_id, target, data["bot_name"],
                             "delegate", data["task"],
                             payload={"context": data.get("context") or []})
            jobs.update_card(conn, card_id, "queued" if approved else "rejected")
            return {"id": approval_id, "status": status}
        if approval["action"] == "dev_push":
            card_id = approval["message_id"]
            data = approval["payload"]
            if approved:
                target = UUID(data["bot_id"])
                owned_bot(conn, user, target)
                push_to = data["base"] if payload.option == "base" else data["branch"]
                jobs.enqueue(conn, approval["conversation_id"], card_id, target, data["bot_name"],
                             "dev_push", f"Subir {data['branch']} para {push_to}",
                             payload={**data, "target": push_to})
                jobs.update_card(conn, card_id, "pushing", target=push_to)
            else:
                jobs.update_card(conn, card_id, "kept")
                post(conn, approval["conversation_id"],
                     f"Combinado, não subi nada. O trabalho continua na branch {data['branch']} da minha máquina.",
                     data["bot_name"])
            return {"id": approval_id, "status": status}
        if approval["action"] == "mcp_call":
            card_id = approval["message_id"]
            data = approval["payload"]
            scope_note: dict = {}
            if approved:
                target = UUID(data["bot_id"])
                owned_bot(conn, user, target)
                if payload.scope != "once":
                    approval_rules.grant(
                        conn, user.company_id, user.id, target, payload.scope,
                        approval["conversation_id"], str(data["server_id"]), data["server"], data["tool"], data.get("recipient"),
                    )
                    scope_note = {"scope": payload.scope}
                jobs.enqueue(conn, approval["conversation_id"], card_id, target, data["bot_name"],
                             "mcp", f"{data['server']} · {data['tool']}", payload=data)
            else:
                post(conn, approval["conversation_id"],
                     f"Combinado, não usei {data['tool']}.", data["bot_name"])
            jobs.update_card(conn, card_id, "queued" if approved else "rejected", **scope_note)
            return {"id": approval_id, "status": status}
        if approval["action"] == "install_mcp":
            card_id = approval["message_id"]
            data = approval["payload"]
            sender = data.get("bot_name") or approval["bot_name"]
            if not approved:
                jobs.update_card(conn, card_id, "rejected")
                post(conn, approval["conversation_id"],
                     f"Combinado, não instalei o servidor {data['name']}.", sender)
                return {"id": approval_id, "status": status}
            try:
                saved = mcp.save(
                    conn, IntegrationOwner(user.company_id, user.id),
                    mcp.ServerInput(name=data["name"], url=data["url"],
                                    token_header=data.get("token_header") or "Authorization", token=payload.token),
                    user.allow_external_ai,
                )
            except (mcp.McpError, LookupError) as exc:
                jobs.update_card(conn, card_id, "error", result=str(exc))
                post(conn, approval["conversation_id"],
                     f"Não consegui instalar o servidor {data['name']}: {exc}", sender)
                return {"id": approval_id, "status": status}
            count = len(saved.get("tools") or [])
            jobs.update_card(conn, card_id, "done",
                             result=f"{saved['name']} instalado com {count} ferramentas.")
            post(conn, approval["conversation_id"],
                 f"Servidor MCP {saved['name']} instalado com {count} ferramentas. "
                 "Ligue-o em um bot nas configurações dele para usar as ferramentas.",
                 sender)
            return {"id": approval_id, "status": status}
        if approval["action"] == "google_call":
            card_id = approval["message_id"]
            data = approval["payload"]
            scope_note: dict = {}
            if approved:
                target = UUID(data["bot_id"])
                owned_bot(conn, user, target)
                if payload.scope != "once":
                    approval_rules.grant(
                        conn, user.company_id, user.id, target, payload.scope,
                        approval["conversation_id"], google_plugins.SERVER, data["server"], data["tool"], data.get("recipient"),
                    )
                    scope_note = {"scope": payload.scope}
                jobs.enqueue(conn, approval["conversation_id"], card_id, target, data["bot_name"],
                             "google", f"{data['server']} · {data['tool']}", payload=data)
            else:
                post(conn, approval["conversation_id"],
                     f"Combinado, não fiz {data['tool']} no Google.", data["bot_name"])
            jobs.update_card(conn, card_id, "queued" if approved else "rejected", **scope_note)
            return {"id": approval_id, "status": status}
        if approval["action"] == "computer_call":
            card_id = approval["message_id"]
            data = approval["payload"]
            scope_note: dict = {}
            if approved:
                target = UUID(data["bot_id"])
                owned_bot(conn, user, target)
                if payload.scope != "once":
                    approval_rules.grant(
                        conn, user.company_id, user.id, target, payload.scope,
                        approval["conversation_id"], desktop.SERVER, desktop.SERVER, data["tool"], data.get("recipient"),
                    )
                    scope_note = {"scope": payload.scope}
                jobs.enqueue(conn, approval["conversation_id"], card_id, target, data["bot_name"],
                             "computer", f"{data['server']} · {data['tool']}", payload=data)
            else:
                post(conn, approval["conversation_id"],
                     f"Combinado, não fiz {data['tool']} no seu computador.", data["bot_name"])
            jobs.update_card(conn, card_id, "queued" if approved else "rejected", **scope_note)
            return {"id": approval_id, "status": status}
        if approved:
            items = approval["payload"]["items"]
            for item in items:
                conn.execute(
                    """INSERT INTO followup_tasks
                           (company_id, user_id, approval_id, lead_id, lead_name, title)
                       VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                    (
                        user.company_id,
                        user.id,
                        approval_id,
                        item["lead_id"],
                        item["lead_name"],
                        item["title"],
                    ),
                )
            names = ", ".join(item["lead_name"] for item in items)
            content = (
                f"Feito. Criei {len(items)} {'tarefa' if len(items) == 1 else 'tarefas'} no CRM "
                f"para {names}. Estão na tela Tarefas."
            )
        else:
            content = "Combinado, não criei as tarefas."
        post(conn, approval["conversation_id"], content, approval["bot_name"])
    return {"id": approval_id, "status": status}


@router.get("/followups")
def followups(conn: DB, user: CurrentUser) -> list[dict]:
    return conn.execute(
        """SELECT f.id, f.lead_id, f.lead_name, f.title, f.created_at, b.name AS bot_name
           FROM followup_tasks f JOIN approvals a ON a.id = f.approval_id
           JOIN conversations c ON c.id = a.conversation_id LEFT JOIN bots b ON b.id = c.bot_id
           WHERE f.company_id = %s AND f.user_id = %s
           ORDER BY f.created_at DESC, f.lead_id LIMIT 100""",
        (user.company_id, user.id),
    ).fetchall()


ROUTINE_COLUMNS = routines.ROUTINE_COLUMNS


@router.get("/routines")
def list_routines(conn: DB, user: CurrentUser, bot_id: UUID | None = None) -> list[dict]:
    return conn.execute(
        f"""SELECT {ROUTINE_COLUMNS} FROM routines r
            JOIN conversations c ON c.id = r.conversation_id LEFT JOIN bots b ON b.id = c.bot_id
            WHERE c.company_id = %s AND c.user_id = %s
                AND (%s::uuid IS NULL OR c.bot_id = %s::uuid)
            ORDER BY r.created_at""",
        (user.company_id, user.id, bot_id, bot_id),
    ).fetchall()


every = routines.every


def routine_call(action: Callable[[], Any]) -> Any:
    try:
        return action()
    except routines.RoutineError as exc:
        raise HTTPException(exc.status, exc.detail) from None


@router.post("/routines", status_code=201)
def create_routine(payload: RoutineInput, conn: DB, user: CurrentUser) -> dict:
    with conn.transaction():
        bot_name = HANNI_NAME
        if payload.bot_id is not None:
            bot = conn.execute(
                "SELECT name FROM bots WHERE id = %s AND company_id = %s AND user_id = %s",
                (payload.bot_id, user.company_id, user.id),
            ).fetchone()
            if bot is None:
                raise HTTPException(404, "Bot não encontrado.")
            bot_name = bot["name"]
        if payload.action == "run_goal":
            if payload.bot_id is None:
                raise HTTPException(422, "Rotinas ficam com um bot da equipe. Escolha um bot.")
            if payload.target:
                raise HTTPException(422, "Essa rotina não confere nada no computador.")
            goal = payload.goal or ""
            conversation_id = conversation_for(conn, user, payload.bot_id)
            routine_id = routine_call(lambda: routines.create(
                conn, conversation_id, goal, payload.interval_minutes, payload.at,
            ))
            post(conn, conversation_id,
                 routines.created_text(goal, payload.interval_minutes, payload.at), bot_name)
            return routines.routine_row(conn, routine_id)
        if payload.goal or payload.at:
            raise HTTPException(422, "Objetivo e horário só valem para a rotina do bot.")
        computer_check = payload.action == "check_computer"
        target = ""
        if computer_check:
            if payload.bot_id is None:
                raise HTTPException(422, "Só bots com computador próprio fazem conferências.")
            if payload.interval_minutes < computer.MIN_INTERVAL:
                raise HTTPException(
                    422, f"Confiro o computador no máximo a cada {computer.MIN_INTERVAL} minutos."
                )
            checked = computer.valid_target(payload.target or "whatsapp")
            if checked is None:
                raise HTTPException(
                    422, "Escolha um app do computador do bot ou um endereço que comece com https://."
                )
            target = checked
        elif payload.target:
            raise HTTPException(422, "Essa rotina não confere nada no computador.")
        conversation_id = conversation_for(conn, user, payload.bot_id)
        if computer_check:
            others = conn.execute(
                """SELECT count(*) AS n FROM routines WHERE conversation_id = %s
                       AND action = 'check_computer' AND active AND target <> %s""",
                (conversation_id, target),
            ).fetchone()
            assert others is not None
            if others["n"] >= computer.MAX_PER_BOT:
                raise HTTPException(
                    409,
                    f"Cada bot confere até {computer.MAX_PER_BOT} itens. Pause um para adicionar outro.",
                )
        # A conferência do computador começa já, para a pessoa ver funcionando.
        first_run = 0 if computer_check else payload.interval_minutes
        conn.execute(
            """INSERT INTO routines (conversation_id, action, target, interval_minutes, next_run_at)
               VALUES (%s, %s, %s, %s, clock_timestamp() + %s * interval '1 minute')
               ON CONFLICT (conversation_id, action, target) WHERE action <> 'run_goal' DO UPDATE SET
                   interval_minutes = excluded.interval_minutes,
                   next_run_at = excluded.next_run_at, active = true, last_error = NULL""",
            (conversation_id, payload.action, target, payload.interval_minutes, first_run),
        )
        if computer_check:
            name = computer.label(target)
            text = (
                f"Combinado: {every(payload.interval_minutes)} eu ligo meu computador, confiro "
                f"se tem novidade em {name} e desligo de novo. Só trabalho quando tiver "
                "novidade, não abro nenhuma conversa e nunca respondo sozinho: te aviso aqui "
                "com um resumo e, se for urgente, um rascunho."
            )
        else:
            text = (
                f'Rotina criada: vou repetir "{ROUTINE_TITLES[payload.action]}" '
                f"{every(payload.interval_minutes)}. A rotina só consulta; "
                "se eu preparar alguma ação, ela espera o seu OK."
            )
        post(conn, conversation_id, text, bot_name)
        row = conn.execute(
            f"""SELECT {ROUTINE_COLUMNS} FROM routines r
                JOIN conversations c ON c.id = r.conversation_id
                LEFT JOIN bots b ON b.id = c.bot_id
                WHERE r.conversation_id = %s AND r.action = %s AND r.target = %s""",
            (conversation_id, payload.action, target),
        ).fetchone()
    assert row is not None
    return row


@router.post("/routines/{routine_id}")
def toggle_routine(routine_id: UUID, payload: RoutineToggle, conn: DB, user: CurrentUser) -> dict:
    with conn.transaction():
        row = conn.execute(
            """UPDATE routines r SET active = %s,
                   next_run_at = CASE WHEN %s AND NOT r.active
                       THEN clock_timestamp() + r.interval_minutes * interval '1 minute'
                       ELSE r.next_run_at END
               FROM conversations c
               WHERE c.id = r.conversation_id AND r.id = %s
                   AND c.company_id = %s AND c.user_id = %s
               RETURNING r.id, r.active""",
            (payload.active, payload.active, routine_id, user.company_id, user.id),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Rotina não encontrada.")
    return row


@router.delete("/routines/{routine_id}", status_code=204)
def delete_routine(routine_id: UUID, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        row = conn.execute(
            """DELETE FROM routines r USING conversations c
               WHERE c.id = r.conversation_id AND r.id = %s AND c.company_id = %s AND c.user_id = %s
               RETURNING r.id""",
            (routine_id, user.company_id, user.id),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Rotina não encontrada.")
    return Response(status_code=204)


@router.post("/routines/{routine_id}/run", status_code=202)
def run_routine_now(routine_id: UUID, conn: DB, user: CurrentUser) -> dict:
    """Roda já: o worker pega a rotina no próximo segundo. Uma rotina pausada volta a valer."""
    with conn.transaction():
        row = conn.execute(
            """UPDATE routines r SET next_run_at = clock_timestamp(), active = true
               FROM conversations c
               WHERE c.id = r.conversation_id AND r.id = %s AND c.company_id = %s AND c.user_id = %s
               RETURNING r.id""",
            (routine_id, user.company_id, user.id),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Rotina não encontrada.")
        return routines.routine_row(conn, routine_id)


@router.post("/routine-proposals/{message_id}/confirm", status_code=201)
def confirm_routine(
    message_id: Annotated[int, Path(gt=0, lt=2**63)], conn: DB, user: CurrentUser
) -> dict:
    with conn.transaction():
        return routine_call(lambda: routines.confirm(conn, user.company_id, user.id, message_id))


@router.post("/routine-proposals/{message_id}/cancel", status_code=204)
def cancel_routine(
    message_id: Annotated[int, Path(gt=0, lt=2**63)], conn: DB, user: CurrentUser
) -> Response:
    with conn.transaction():
        routine_call(lambda: routines.cancel(conn, user.company_id, user.id, message_id))
    return Response(status_code=204)


def watch_call(action: Callable[[], Any]) -> Any:
    try:
        return action()
    except watch.WatchError as exc:
        raise HTTPException(exc.status, exc.detail) from exc


@router.get("/watches")
def watches(conn: DB, user: CurrentUser) -> dict:
    with conn.transaction():
        return watch.listing(conn, user.company_id, user.id)


@router.post("/watches", status_code=201)
def create_watch(payload: WatchInput, conn: DB, user: CurrentUser) -> dict:
    """Vigia criado direto na tela Vigias, sem passar pelo chat."""
    with conn.transaction():
        bot = conn.execute(
            "SELECT name FROM bots WHERE id = %s AND company_id = %s AND user_id = %s",
            (payload.bot_id, user.company_id, user.id),
        ).fetchone()
        if bot is None:
            raise HTTPException(404, "Bot não encontrado.")
        conversation_id = conversation_for(conn, user, payload.bot_id)
        result = watch_call(lambda: watch.create(
            conn, conversation_id, bot["name"], payload.source, payload.what, payload.urgent_when,
            payload.interval_minutes,
        ))
    assert isinstance(result, dict)
    return result


@router.post("/watch-proposals/{message_id}/confirm", status_code=201)
def confirm_watch(
    message_id: Annotated[int, Path(gt=0, lt=2**63)], conn: DB, user: CurrentUser
) -> dict:
    with conn.transaction():
        result = watch_call(lambda: watch.confirm(conn, user.company_id, user.id, message_id))
    assert isinstance(result, dict)
    return result


@router.post("/watch-proposals/{message_id}/cancel", status_code=204)
def cancel_watch(
    message_id: Annotated[int, Path(gt=0, lt=2**63)], conn: DB, user: CurrentUser
) -> Response:
    with conn.transaction():
        watch_call(lambda: watch.cancel(conn, user.company_id, user.id, message_id))
    return Response(status_code=204)


@router.post("/watches/{watch_id}")
def change_watch(watch_id: UUID, payload: WatchChange, conn: DB, user: CurrentUser) -> dict:
    with conn.transaction():
        result = watch_call(
            lambda: watch.update(
                conn,
                user.company_id,
                user.id,
                watch_id,
                active=payload.active,
                urgent_when=payload.urgent_when,
                interval_minutes=payload.interval_minutes,
            )
        )
    assert isinstance(result, dict)
    return result


class AgentDocsInput(Payload):
    agents: Annotated[str | None, StringConstraints(max_length=20_000)] = None
    memory: Annotated[str | None, StringConstraints(max_length=20_000)] = None
    history_limit: Annotated[int | None, Field(ge=20, le=400)] = None
    history_chars: Annotated[int | None, Field(ge=8_000, le=400_000)] = None


def _agent_docs_view(conn: Connection, user: CurrentUser) -> dict:
    docs = memory.load_docs(conn, user.company_id, user.id)
    hist_limit, hist_chars = memory.parse_context_limits(docs.get("context", ""))
    return {
        "agents": docs.get("agents", ""),
        "memory": docs.get("memory", ""),
        "history_limit": hist_limit,
        "history_chars": hist_chars,
    }


@router.get("/me/agent-docs")
def get_agent_docs(conn: DB, user: CurrentUser) -> dict:
    """Documentos editáveis da pessoa: instruções gerais (AGENTS.md), memória curada (MEMORY.md)
    e o orçamento de contexto do histórico."""
    with conn.transaction():
        return _agent_docs_view(conn, user)


@router.put("/me/agent-docs")
def update_agent_docs(payload: AgentDocsInput, conn: DB, user: CurrentUser) -> dict:
    with conn.transaction():
        if payload.agents is not None:
            memory.save_doc(conn, user.company_id, user.id, "agents", payload.agents)
        if payload.memory is not None:
            memory.save_doc(conn, user.company_id, user.id, "memory", payload.memory)
        if payload.history_limit is not None or payload.history_chars is not None:
            docs = memory.load_docs(conn, user.company_id, user.id)
            current_limit, current_chars = memory.parse_context_limits(docs.get("context", ""))
            memory.save_doc(
                conn, user.company_id, user.id, "context",
                json.dumps({
                    "history_limit": payload.history_limit or current_limit,
                    "history_chars": payload.history_chars or current_chars,
                }),
            )
        return _agent_docs_view(conn, user)


class SkillInstallInput(Payload):
    skill_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


@router.post("/bots/{bot_id}/skills")
def install_bot_skill(
    bot_id: UUID, payload: SkillInstallInput, conn: DB, user: CurrentUser,
) -> Bot:
    """Instala uma skill num bot existente (Marketplace): atualiza a escolha e o briefing."""
    skill = next((item for item in bot_skills.SKILLS if item.id == payload.skill_id), None)
    if skill is None or skill.id == bot_skills.UNIVERSAL.id:
        raise HTTPException(422, "Escolha uma skill específica do catálogo.")
    with conn.transaction():
        owned_bot(conn, user, bot_id)
        row = conn.execute(
            f"SELECT {BOT_COLUMNS} FROM bots WHERE id = %s AND company_id = %s AND user_id = %s FOR UPDATE",
            (bot_id, user.company_id, user.id),
        ).fetchone()
        assert row is not None
        current = list(row["skills"] or [])
        if skill.id not in current:
            specifics = [item for item in current if item != bot_skills.UNIVERSAL.id]
            if len(specifics) >= 3:
                raise HTTPException(
                    422, "Este bot já tem 3 skills específicas. Remova uma nas configurações dele.",
                )
            current.append(skill.id)
        instructions = bot_skills.with_explicit_skills(
            row["name"], row["instructions"], row["focus"], current,
        )
        updated = conn.execute(
            f"""UPDATE bots SET skills = %s, instructions = %s
                WHERE id = %s RETURNING {BOT_COLUMNS}""",
            (current, instructions, bot_id),
        ).fetchone()
        assert updated is not None
        return Bot(**updated)


@router.get("/skills")
def list_skills(user: CurrentUser) -> dict:
    """Catálogo de skills embutidas (metadados para o seletor por bot)."""
    return {"skills": bot_skills.catalog_metadata()}


@router.get("/memories")
def list_memories(conn: DB, user: CurrentUser) -> list[dict]:
    with conn.transaction():
        return memory.listing(conn, user.company_id, user.id)


@router.delete("/memories", status_code=204)
def clear_memories(conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        conn.execute(
            "DELETE FROM bot_memories WHERE company_id = %s AND user_id = %s",
            (user.company_id, user.id),
        )
    return Response(status_code=204)


class MemoryReview(Payload):
    memory_id: BotId
    approve: bool


@router.post("/chat/memory-review")
def review_memory_review(payload: MemoryReview, conn: DB, user: CurrentUser) -> dict:
    """Cartão de memória do chat: aprovar põe o item na memória dos bots; recusar apaga."""
    with conn.transaction():
        reviewed = memory.review(conn, user.company_id, user.id, payload.memory_id, payload.approve)
        if reviewed is None:
            raise HTTPException(404, "Esse item já não está aguardando confirmação.")
        status, message_id = reviewed
        if message_id is not None:
            conn.execute(
                "UPDATE messages SET payload = payload || %s WHERE id = %s",
                (Jsonb({"status": status}), message_id),
            )
    return {"status": status}


@router.delete("/memories/{memory_id}", status_code=204)
def delete_memory(memory_id: UUID, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        gone = conn.execute(
            "DELETE FROM bot_memories WHERE id = %s AND company_id = %s AND user_id = %s RETURNING id",
            (memory_id, user.company_id, user.id),
        ).fetchone()
    if gone is None:
        raise HTTPException(404, "Esse item da memória não existe.")
    return Response(status_code=204)


@router.get("/approval-rules")
def list_approval_rules(conn: DB, user: CurrentUser) -> list[dict]:
    """Permissões salvas pela pessoa ("nesta conversa"/"sempre para este agente")."""
    with conn.transaction():
        return approval_rules.listing(conn, user.company_id, user.id)


@router.delete("/approval-rules/{rule_id}", status_code=204)
def delete_approval_rule(rule_id: UUID, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        if not approval_rules.revoke(conn, user.company_id, user.id, rule_id):
            raise HTTPException(404, "Essa permissão não existe.")
    return Response(status_code=204)


@router.delete("/watches/{watch_id}", status_code=204)
def delete_watch(watch_id: UUID, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        watch_call(lambda: watch.delete(conn, user.company_id, user.id, watch_id))
    return Response(status_code=204)


@router.post("/watches/{watch_id}/key")
def rotate_watch_key(watch_id: UUID, conn: DB, user: CurrentUser) -> dict:
    """Gera a chave do endereço de entrada. Ela aparece só agora; a anterior para de valer."""
    with conn.transaction():
        key = watch_call(lambda: watch.rotate_key(conn, user.company_id, user.id, watch_id))
    return {"key": key, "url": f"/api/hooks/watches/{watch_id}/events"}


@router.post("/watches/{watch_id}/test", status_code=202)
def test_watch(watch_id: UUID, conn: DB, user: CurrentUser) -> dict:
    with conn.transaction():
        watch_call(lambda: watch.test_event(conn, user.company_id, user.id, watch_id))
    return {"queued": True}


@router.post("/watch-events/{event_id}")
def decide_alert(
    event_id: Annotated[int, Path(gt=0, lt=2**63)],
    payload: AlertDecision,
    conn: DB,
    user: CurrentUser,
) -> dict:
    with conn.transaction():
        result = watch_call(
            lambda: watch.resolve(conn, user.company_id, user.id, event_id, payload.status)
        )
    assert isinstance(result, dict)
    return result


@router.post("/hooks/watches/{watch_id}/events", status_code=202)
def watch_hook(
    watch_id: UUID,
    event: HookEvent,
    conn: DB,
    x_watch_key: Annotated[str, Header(max_length=200)] = "",
) -> dict:
    if not (event.subject or event.text):
        raise HTTPException(422, "Mande pelo menos subject ou text.")
    item = watch.item_from_hook(event.id, event.sender, event.subject, event.text)
    with conn.transaction():
        added = watch_call(lambda: watch.ingest(conn, watch_id, x_watch_key, item))
    return {"accepted": True, "duplicate": not added}


def user_from_token(token: str | None) -> User | None:
    if not token:
        return None
    with connect() as conn:
        try:
            return require_user(conn, token)
        except HTTPException:
            return None


@router.get("/events")
async def events(dot_session: SessionToken = None) -> StreamingResponse:
    """Server-Sent Events: avisa quando chega mensagem nova ou quando um bot começa/termina."""
    user = await asyncio.to_thread(user_from_token, dot_session)
    if user is None:
        raise HTTPException(401, "Entre para acessar o Dot.")
    me = str(user.id)

    async def stream() -> AsyncIterator[str]:
        async with await psycopg.AsyncConnection.connect(
            os.getenv("DATABASE_URL", ""), autocommit=True
        ) as listener:
            await listener.execute("LISTEN dot_events")
            yield "retry: 3000\n\n"
            while True:
                current = await asyncio.to_thread(user_from_token, dot_session)
                if current is None or str(current.id) != me:
                    return  # Saiu, trocou de espaço ou perdeu o acesso: o app reconecta com a identidade atual.
                async for note in listener.notifies(timeout=15):
                    try:
                        event = json.loads(note.payload)
                    except ValueError:
                        continue
                    if str(event.get("user_id")) != me:
                        continue
                    data = {key: event.get(key) for key in ("bot_id", "kind", "busy", "step")}
                    if event.get("type") == "delta":
                        data["text"] = event.get("text", "")
                    yield f"event: {event.get('type', 'message')}\ndata: {json.dumps(data)}\n\n"
                yield ": ping\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/proposals/{proposal_id}/confirm")
def confirm(proposal_id: UUID, conn: DB, user: CurrentUser) -> dict:
    with conn.transaction():
        proposal = conn.execute(
            """SELECT p.conversation_id, p.run_at, p.run_at > clock_timestamp() AS valid,
                      b.name AS bot_name
               FROM proposals p JOIN conversations c ON c.id = p.conversation_id
               LEFT JOIN bots b ON b.id = c.bot_id
               WHERE p.id = %s AND p.dismissed_at IS NULL AND c.company_id = %s AND c.user_id = %s
                   AND p.message_id > c.cleared_through_message_id
               FOR UPDATE OF p""",
            (proposal_id, user.company_id, user.id),
        ).fetchone()
        if not proposal:
            raise HTTPException(404, "Proposta não encontrada.")
        existing = conn.execute(
            "SELECT id FROM tasks WHERE proposal_id = %s", (proposal_id,)
        ).fetchone()
        if existing:
            return existing
        if not proposal["valid"]:
            raise HTTPException(
                409, "O horário da proposta passou. Peça um novo agendamento no chat."
            )
        row = conn.execute(
            """INSERT INTO tasks (company_id, user_id, conversation_id, proposal_id, run_at)
               VALUES (%s, %s, %s, %s, %s) RETURNING id""",
            (
                user.company_id,
                user.id,
                proposal["conversation_id"],
                proposal_id,
                proposal["run_at"],
            ),
        ).fetchone()
        append_message(
            conn,
            proposal["conversation_id"],
            "assistant",
            "Agendamento confirmado. A próxima checagem está na aba Tarefas.",
            proposal["bot_name"],
        )
        assert row is not None
        return row


@router.get("/tasks")
def tasks(conn: DB, user: CurrentUser) -> list[dict]:
    return conn.execute(
        """SELECT t.id, t.status, t.run_at, t.error, e.finished_at,
                  jsonb_array_length(r.missing) AS missing_count
           FROM tasks t LEFT JOIN executions e ON e.task_id = t.id
           LEFT JOIN tool_results r ON r.id = e.checked_result_id
           WHERE t.company_id = %s AND t.user_id = %s
           ORDER BY (t.status = 'pending') DESC, t.run_at DESC, t.id DESC LIMIT 100""",
        (user.company_id, user.id),
    ).fetchall()


@router.post("/tasks/{task_id}/cancel", status_code=204)
def cancel(task_id: UUID, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        row = conn.execute(
            """SELECT status FROM tasks
               WHERE id = %s AND company_id = %s AND user_id = %s FOR UPDATE""",
            (task_id, user.company_id, user.id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Tarefa não encontrada.")
        if row["status"] not in {"pending", "cancelled"}:
            raise HTTPException(409, "A tarefa já foi executada.")
        conn.execute("UPDATE tasks SET status = 'cancelled' WHERE id = %s", (task_id,))
    return Response(status_code=204)


@router.get("/notifications")
def notifications(conn: DB, user: CurrentUser) -> list[dict]:
    return conn.execute(
        """SELECT n.id, n.content, n.created_at, n.read_at FROM notifications n
           JOIN tasks t ON t.id = n.task_id
           WHERE t.company_id = %s AND t.user_id = %s
           ORDER BY n.created_at DESC, n.id DESC LIMIT 100""",
        (user.company_id, user.id),
    ).fetchall()


@router.post("/notifications/{notification_id}/read", status_code=204)
def read_notification(notification_id: UUID, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        result = conn.execute(
            """UPDATE notifications n SET read_at = COALESCE(n.read_at, clock_timestamp())
               FROM tasks t WHERE t.id = n.task_id AND n.id = %s
               AND t.company_id = %s AND t.user_id = %s""",
            (notification_id, user.company_id, user.id),
        )
        if not result.rowcount:
            raise HTTPException(404, "Notificação não encontrada.")
    return Response(status_code=204)


# Depois das dependências acima, que estas rotas importam.
from .activity import router as activity_router  # noqa: E402
from .billing_api import router as billing_router  # noqa: E402
from .company_api import router as company_router  # noqa: E402
from .company_cards_api import router as cards_router  # noqa: E402
from .custom_plans import router as custom_plans_router  # noqa: E402
from .customers_api import router as customers_router  # noqa: E402
from .files_api import router as files_router  # noqa: E402
from .first_steps_api import router as first_steps_router  # noqa: E402
from .goals_api import router as goals_router  # noqa: E402
from .inbox_api import router as inbox_router  # noqa: E402
from .memory_import import router as import_router  # noqa: E402
from .today_api import router as today_router  # noqa: E402
from .trial_api import router as trial_router  # noqa: E402
from .plugins_api import router as plugins_router  # noqa: E402
from .practice_api import router as practice_router  # noqa: E402
from .push_api import router as push_router  # noqa: E402
from .site_logins_api import router as logins_router  # noqa: E402
from .spaces_api import router as spaces_router  # noqa: E402
from .team_api import router as team_router  # noqa: E402

for item in (router, activity_router, plugins_router, files_router, company_router, cards_router, push_router, inbox_router, today_router,
             trial_router, billing_router, practice_router, spaces_router, team_router, logins_router, first_steps_router,
             goals_router, import_router, customers_router, custom_plans_router):
    app.include_router(item)
