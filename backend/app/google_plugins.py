"""Google Agenda, Gmail e Drive: OAuth por pessoa, leitura e alterações aprovadas por Zaibot."""

import base64
import hashlib
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from urllib.parse import urlencode, urlsplit
from uuid import UUID

import httpx

from .db import Connection
from . import google_workspace, office
from .providers import ToolResult, ToolSpec
from .secret_store import decrypt_key, encrypt_key

OAUTH_STATE_SECONDS = 10 * 60
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GMAIL_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
CALENDAR_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
DRIVE_URL = "https://www.googleapis.com/drive/v3/files"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive"
MAX_DRIVE_BYTES = 6 * 1024 * 1024
MAX_WRITE_BYTES = 1 * 1024 * 1024
# Ferramentas que alteram dados: só rodam depois de aprovação explícita da pessoa.
WRITE_TOOLS = {
    "email_rascunho", "email_organizar", "agenda_criar", "drive_editar", "drive_upload",
} | google_workspace.WRITE_TOOLS
DRIVE_EXPORTS = {
    "application/vnd.google-apps.document": "text/plain",
    "application/vnd.google-apps.spreadsheet": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.google-apps.presentation": "text/plain",
}
DRIVE_MIMES = {
    "text/plain", "text/markdown", "text/csv", "application/json", "application/pdf",
    office.DOCX, office.XLSX, office.PPTX,
}
# gmail.compose é exigido pela API para criar rascunhos; o código nunca chama o envio.
SCOPES = (
    "openid", "email",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/calendar.events",
    DRIVE_SCOPE,
    google_workspace.TASKS_SCOPE,
)
SERVER = "Google pessoal"
# Cada serviço é um plugin separado na tela: a pessoa escolhe quais bots usam qual.
PRODUCTS = ("gmail", "agenda", "drive", "docs", "sheets", "slides", "tasks")
GMAIL_MODIFY = "https://www.googleapis.com/auth/gmail.modify"
GMAIL_COMPOSE = "https://www.googleapis.com/auth/gmail.compose"
CALENDAR_EVENTS = "https://www.googleapis.com/auth/calendar.events"
DOCS_SCOPE = "https://www.googleapis.com/auth/documents"
SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"
SLIDES_SCOPE = "https://www.googleapis.com/auth/presentations"
IDENTITY_SCOPES = ("openid", "email")
# Login por serviço: cada plugin pede só as permissões dele no OAuth2.
PRODUCT_SCOPES: dict[str, tuple[str, ...]] = {
    "gmail": (GMAIL_MODIFY, GMAIL_COMPOSE),
    "agenda": (CALENDAR_EVENTS,),
    "drive": (DRIVE_SCOPE,),
    "docs": (DOCS_SCOPE,),
    "sheets": (SHEETS_SCOPE,),
    "slides": (SLIDES_SCOPE,),
    "tasks": (google_workspace.TASKS_SCOPE,),
}
SERVICE_SCOPES = frozenset(
    scope for scopes in PRODUCT_SCOPES.values() for scope in scopes) | {DRIVE_SCOPE}


def _availability(row) -> dict[str, bool]:
    """Quais produtos a conexão pode usar, pelos escopos concedidos (legado usa as flags)."""
    products = {name: False for name in PRODUCTS}
    if not row:
        return products
    granted = set(str(row.get("scopes") or "").split())
    if granted:
        drive = DRIVE_SCOPE in granted
        products.update({
            "gmail": GMAIL_MODIFY in granted,
            "agenda": CALENDAR_EVENTS in granted,
            "drive": drive,
            "docs": DOCS_SCOPE in granted or drive,
            "sheets": SHEETS_SCOPE in granted or drive,
            "slides": SLIDES_SCOPE in granted or drive,
            "tasks": google_workspace.TASKS_SCOPE in granted,
        })
        return products
    products["gmail"] = products["agenda"] = True
    products["drive"] = products["docs"] = products["sheets"] = products["slides"] = bool(
        row.get("drive_enabled"))
    products["tasks"] = bool(row.get("tasks_enabled"))
    return products
TOOL_PRODUCTS = {
    "email_consultar": "gmail", "email_rascunho": "gmail", "email_organizar": "gmail",
    "agenda_consultar": "agenda", "agenda_criar": "agenda",
    "drive_buscar": "drive", "drive_ler": "drive", "drive_editar": "drive", "drive_upload": "drive",
    **{name: tool.product for name, tool in google_workspace.TOOLS.items()},
}
GMAIL_DRAFTS_URL = "https://gmail.googleapis.com/gmail/v1/users/me/drafts"
GMAIL_LABELS_URL = "https://gmail.googleapis.com/gmail/v1/users/me/labels"
DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
EDITABLE_MIMES = {"text/plain", "text/markdown", "text/csv", "application/json"}


class GooglePluginError(Exception):
    pass


def configuration() -> tuple[str, str, str] | None:
    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    redirect = os.getenv("GOOGLE_REDIRECT_URI", "").strip()
    parsed = urlsplit(redirect)
    local = parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"}
    if not client_id or not secret or not redirect or not (parsed.scheme == "https" or local):
        return None
    if (parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.netloc
            or parsed.path != "/api/plugins/google/callback"):
        return None
    return client_id, secret, redirect


def scope(company_id: UUID, user_id: UUID) -> str:
    return f"{company_id}:{user_id}:google"


def start(conn: Connection, company_id: UUID, user_id: UUID, product: str | None = None,
          approval_id: UUID | None = None) -> str:
    """approval_id: cartão do chat que pediu o login e continua na volta."""
    configured = configuration()
    if configured is None:
        raise GooglePluginError("Configure GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET e GOOGLE_REDIRECT_URI.")
    state = secrets.token_urlsafe(32)
    conn.execute(
        """INSERT INTO google_oauth_states (state_hash, company_id, user_id, expires_at, approval_id)
           VALUES (%s, %s, %s, clock_timestamp() + %s * interval '1 second',
               (SELECT a.id FROM approvals a JOIN conversations c ON c.id = a.conversation_id
                WHERE a.id = %s AND c.company_id = %s AND c.user_id = %s))""",
        (hashlib.sha256(state.encode()).hexdigest(), company_id, user_id, OAUTH_STATE_SECONDS,
         approval_id, company_id, user_id),
    )
    client_id, _, redirect = configured
    # Login por serviço pede só as permissões daquele produto; sem produto, pede tudo.
    scopes = (IDENTITY_SCOPES + PRODUCT_SCOPES[product]
              if product in PRODUCT_SCOPES else SCOPES)
    return AUTH_URL + "?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect, "response_type": "code",
        "scope": " ".join(scopes), "access_type": "offline",
        # Reconectar devolve o conjunto inteiro já concedido, não só o que mudou.
        "include_granted_scopes": "true",
        "prompt": "consent", "state": state,
    })


def finish(conn: Connection, company_id: UUID, user_id: UUID, state: str, code: str) -> UUID | None:
    """Conclui o login e devolve o cartão do chat que o abriu, se houver."""
    configured = configuration()
    if configured is None or not state or not code or len(state) > 200 or len(code) > 4096:
        raise GooglePluginError("Conexão Google indisponível ou expirada.")
    row = conn.execute(
        """DELETE FROM google_oauth_states WHERE state_hash = %s AND company_id = %s
           AND user_id = %s AND expires_at > clock_timestamp() RETURNING approval_id""",
        (hashlib.sha256(state.encode()).hexdigest(), company_id, user_id),
    ).fetchone()
    if row is None:
        raise GooglePluginError("Autorização expirada. Inicie a conexão novamente.")
    conn.commit()  # Estado de uso único, inclusive se a troca do código falhar.
    client_id, secret, redirect = configured
    try:
        with httpx.Client(timeout=12, trust_env=False) as client:
            response = client.post(TOKEN_URL, data={
                "client_id": client_id, "client_secret": secret, "redirect_uri": redirect,
                "grant_type": "authorization_code", "code": code,
            })
            response.raise_for_status()
            tokens = response.json()
            if not isinstance(tokens, dict):
                raise GooglePluginError("Falha ao conectar ao Google. Tente novamente.")
            granted = set(str(tokens.get("scope") or "").split())
            # Concessão parcial vale: cada serviço liga conforme a permissão aceita
            # na tela do Google, em vez de derrubar a conexão inteira. Escopos de
            # logins anteriores por serviço continuam valendo (união com os salvos).
            existing_row = conn.execute(
                "SELECT email, scopes, refresh_token FROM google_connections "
                "WHERE company_id = %s AND user_id = %s",
                (company_id, user_id),
            ).fetchone()
            stored = set(str(existing_row.get("scopes") or "").split()) if existing_row else set()
            granted |= stored
            drive_enabled = DRIVE_SCOPE in granted
            write_enabled = (
                GMAIL_MODIFY in granted and GMAIL_COMPOSE in granted
                and CALENDAR_EVENTS in granted and drive_enabled
            )
            tasks_enabled = google_workspace.TASKS_SCOPE in granted
            if not (granted & SERVICE_SCOPES):
                raise GooglePluginError("O Google não concedeu as permissões solicitadas.")
            access = tokens.get("access_token")
            refresh = tokens.get("refresh_token")
            if not isinstance(access, str) or not access:
                raise GooglePluginError("O Google não devolveu um acesso válido. Tente novamente.")
            identity = client.get(USERINFO_URL, headers={"Authorization": f"Bearer {access}"})
            identity.raise_for_status()
            email = identity.json().get("email")
            if not isinstance(email, str) or not email or len(email) > 320:
                raise GooglePluginError("Não foi possível identificar a conta Google.")
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise GooglePluginError("Falha ao conectar ao Google. Tente novamente.") from exc
    expires = datetime.now(timezone.utc) + timedelta(seconds=max(60, min(int(tokens.get("expires_in", 3600)), 86400)))
    key_scope = scope(company_id, user_id)
    # Sem refresh_token novo (reconexão sem novo consentimento), vale o que já está salvo.
    if isinstance(refresh, str) and refresh:
        encrypted_refresh = encrypt_key(key_scope + ":refresh", refresh)
    elif existing_row is not None:
        encrypted_refresh = existing_row["refresh_token"]
    else:
        raise GooglePluginError("O Google não devolveu uma conexão renovável. Tente novamente.")
    conn.execute(
        """INSERT INTO google_connections
           (company_id, user_id, email, access_token, refresh_token, expires_at, drive_enabled, write_enabled,
            tasks_enabled, scopes)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (company_id, user_id) DO UPDATE SET
             email = EXCLUDED.email, access_token = EXCLUDED.access_token,
             refresh_token = EXCLUDED.refresh_token, expires_at = EXCLUDED.expires_at,
             drive_enabled = EXCLUDED.drive_enabled, write_enabled = EXCLUDED.write_enabled,
             tasks_enabled = EXCLUDED.tasks_enabled, scopes = EXCLUDED.scopes,
             connected_at = clock_timestamp()""",
        (company_id, user_id, email, encrypt_key(key_scope + ":access", access),
         encrypted_refresh, expires, drive_enabled, write_enabled, tasks_enabled,
         " ".join(sorted(granted))),
    )
    # Trocar de conta tira o acesso dos bots. Reconectar a mesma, para liberar mais um serviço,
    # mantém o que a pessoa já tinha escolhido e não concede nada novo.
    if existing_row is None or existing_row["email"].casefold() != email.casefold():
        conn.execute("DELETE FROM google_bot_access WHERE company_id = %s AND user_id = %s", (company_id, user_id))
    conn.commit()
    return row["approval_id"]


def status(conn: Connection, company_id: UUID, user_id: UUID) -> dict:
    row = conn.execute(
        """SELECT email, drive_enabled, write_enabled, tasks_enabled, scopes FROM google_connections
           WHERE company_id = %s AND user_id = %s""",
        (company_id, user_id),
    ).fetchone()
    access = conn.execute(
        "SELECT bot_id, products FROM google_bot_access WHERE company_id = %s AND user_id = %s",
        (company_id, user_id),
    ).fetchall() if row else []
    products = _availability(row)
    granted = set(str(row.get("scopes") or "").split()) if row else set()
    return {"configured": configuration() is not None, "connected": row is not None,
            "email": row["email"] if row else None,
            "products": products,
            "drive_enabled": bool(row and (products["drive"] or row["drive_enabled"])),
            "write_enabled": bool(row and (row.get("write_enabled") and not granted or
                             {GMAIL_MODIFY, GMAIL_COMPOSE, CALENDAR_EVENTS, DRIVE_SCOPE} <= granted)),
            "tasks_enabled": bool(row and products["tasks"]),
            "bot_ids": [str(item["bot_id"]) for item in access],
            "bot_products": {str(item["bot_id"]): [p for p in PRODUCTS if p in (item["products"] or [])]
                             for item in access}}


def disconnect(conn: Connection, company_id: UUID, user_id: UUID) -> None:
    row = conn.execute(
        "SELECT refresh_token FROM google_connections WHERE company_id = %s AND user_id = %s",
        (company_id, user_id),
    ).fetchone()
    if row:
        try:
            token = decrypt_key(scope(company_id, user_id) + ":refresh", row["refresh_token"])
            with httpx.Client(timeout=5, trust_env=False) as client:
                client.post("https://oauth2.googleapis.com/revoke", data={"token": token})
        except (httpx.HTTPError, ValueError):
            pass  # A cópia local é removida mesmo se Google estiver indisponível.
    conn.execute("DELETE FROM google_connections WHERE company_id = %s AND user_id = %s",
                 (company_id, user_id))
    conn.commit()


def grant(conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID, enabled: bool,
          product: str | None = None) -> None:
    """Liga/desliga um serviço (ou todos, sem product) do Google para um Zaibot."""
    allow(conn, company_id, user_id, bot_id, product, enabled=enabled)
    conn.commit()


def allow(conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID,
          product: str | None = None, *, enabled: bool = True) -> None:
    """O mesmo que `grant`, dentro da transação de quem chama."""
    if product is not None and product not in PRODUCTS:
        raise GooglePluginError("Serviço Google desconhecido.")
    owned = conn.execute(
        "SELECT 1 FROM bots WHERE company_id = %s AND user_id = %s AND id = %s",
        (company_id, user_id, bot_id),
    ).fetchone()
    if owned is None:
        raise GooglePluginError("Zaibot não encontrado nesta conta.")
    if enabled:
        products = list(PRODUCTS) if product is None else [product]
        row = conn.execute(
            """INSERT INTO google_bot_access (company_id, user_id, bot_id, products)
               SELECT company_id, user_id, %s, %s FROM google_connections
               WHERE company_id = %s AND user_id = %s
               ON CONFLICT (company_id, user_id, bot_id) DO UPDATE SET products = ARRAY(
                 SELECT DISTINCT unnest(google_bot_access.products || EXCLUDED.products))
               RETURNING bot_id""",
            (bot_id, products, company_id, user_id),
        ).fetchone()
        if row is None and not conn.execute(
            "SELECT 1 FROM google_connections WHERE company_id = %s AND user_id = %s",
            (company_id, user_id),
        ).fetchone():
            raise GooglePluginError("Conecte sua conta Google primeiro.")
    elif product is not None:
        conn.execute(
            """UPDATE google_bot_access SET products = array_remove(products, %s)
               WHERE company_id = %s AND user_id = %s AND bot_id = %s""",
            (product, company_id, user_id, bot_id),
        )
        conn.execute(
            """DELETE FROM google_bot_access WHERE company_id = %s AND user_id = %s
               AND bot_id = %s AND cardinality(products) = 0""",
            (company_id, user_id, bot_id),
        )
    else:
        conn.execute(
            "DELETE FROM google_bot_access WHERE company_id = %s AND user_id = %s AND bot_id = %s",
            (company_id, user_id, bot_id),
        )


def specs(conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID) -> list[ToolSpec]:
    # Em transação própria: solta, ela deixaria o turno inteiro do chat numa transação só, com o
    # saldo da empresa travado até a resposta sair.
    with conn.transaction():
        enabled = conn.execute(
            """SELECT products FROM google_bot_access
               WHERE company_id = %s AND user_id = %s AND bot_id = %s""",
            (company_id, user_id, bot_id),
        ).fetchone()
        if enabled is None:
            return []
        allowed = set(enabled.get("products") or PRODUCTS)
        return [spec for spec in _all_specs(conn, company_id, user_id)
                if TOOL_PRODUCTS.get(spec.name) in allowed]


def _all_specs(conn: Connection, company_id: UUID, user_id: UUID) -> list[ToolSpec]:
    available = [
        ToolSpec(server=SERVER, name="agenda_consultar", read_only=True,
                 description="Leia até 10 compromissos da Agenda Google dos próximos 7 dias. Nunca crie eventos.",
                 input_schema={"type": "object", "properties": {}}),
        ToolSpec(server=SERVER, name="email_consultar", read_only=True,
                 description="Leia id, assunto, remetente, data e resumo de até 10 e-mails recentes da caixa de entrada. Use o id em email_organizar.",
                 input_schema={"type": "object", "properties": {}}),
    ]
    drive = conn.execute(
        """SELECT drive_enabled, write_enabled, tasks_enabled, scopes FROM google_connections
           WHERE company_id = %s AND user_id = %s""",
        (company_id, user_id),
    ).fetchone()
    prods = _availability(drive)
    granted = set(str(drive.get("scopes") or "").split()) if drive else set()
    legacy_write = bool(drive and drive.get("write_enabled") and not granted)
    if drive and prods["drive"]:
        available.extend([
            ToolSpec(server=SERVER, name="drive_buscar", read_only=True,
                     description="Busque até 20 arquivos no Google Drive pelo nome ou conteúdo. Retorna id, tipo, data e link; não altera arquivos.",
                     input_schema={"type": "object", "properties": {
                         "query": {"type": "string", "minLength": 1, "maxLength": 100},
                     }, "required": ["query"], "additionalProperties": False}),
            ToolSpec(server=SERVER, name="drive_ler", read_only=True,
                     description="Leia o texto de um arquivo Google Docs, Sheets, Slides, PDF, Word, Excel, PowerPoint ou texto obtido em drive_buscar. Até 6 MB; não altera arquivos.",
                     input_schema={"type": "object", "properties": {
                         "file_id": {"type": "string", "minLength": 3, "maxLength": 200},
                     }, "required": ["file_id"], "additionalProperties": False}),
        ])
    # Alterações: a pessoa aprova cada uma antes de rodar. Gmail nunca envia mensagens.
    # Conexões antigas (só leitura) não veem as ferramentas de escrita até reconectar.
    if drive and (legacy_write or granted):
        available.extend([
            ToolSpec(server=SERVER, name="email_rascunho", read_only=False,
                     description="Crie um rascunho de e-mail no Gmail (para, assunto e texto). Nunca envia a mensagem; a pessoa revisa e envia manualmente.",
                     input_schema={"type": "object", "properties": {
                         "to": {"type": "string", "minLength": 3, "maxLength": 254},
                         "subject": {"type": "string", "minLength": 1, "maxLength": 200},
                         "body": {"type": "string", "minLength": 1, "maxLength": 8000},
                     }, "required": ["to", "subject", "body"], "additionalProperties": False}),
            ToolSpec(server=SERVER, name="email_organizar", read_only=False,
                     description="Organize um e-mail do Gmail: arquivar, marcar como lido/não lido, ou adicionar/remover um marcador pelo nome. Nunca envia nem apaga mensagens.",
                     input_schema={"type": "object", "properties": {
                         "message_id": {"type": "string", "minLength": 1, "maxLength": 64},
                         "action": {"type": "string",
                                    "enum": ["arquivar", "marcar_lido", "marcar_nao_lido", "marcador"]},
                         "label": {"type": "string", "minLength": 1, "maxLength": 100},
                         "remove": {"type": "boolean"},
                     }, "required": ["message_id", "action"], "additionalProperties": False}),
            ToolSpec(server=SERVER, name="agenda_criar", read_only=False,
                     description="Crie um evento na Agenda Google com título, início e fim (ISO 8601 com fuso). Não convida participantes nem envia notificações.",
                     input_schema={"type": "object", "properties": {
                         "summary": {"type": "string", "minLength": 1, "maxLength": 200},
                         "start": {"type": "string", "minLength": 10, "maxLength": 40},
                         "end": {"type": "string", "minLength": 10, "maxLength": 40},
                         "description": {"type": "string", "maxLength": 2000},
                         "location": {"type": "string", "maxLength": 200},
                     }, "required": ["summary", "start", "end"], "additionalProperties": False}),
        ])
    if drive and prods["drive"] and (legacy_write or granted):
        available.extend([
            ToolSpec(server=SERVER, name="drive_editar", read_only=False,
                     description="Substitua o conteúdo de um arquivo de texto do Drive (txt, markdown, csv, json) obtido em drive_buscar. Não edita Google Docs nem binários; não compartilha.",
                     input_schema={"type": "object", "properties": {
                         "file_id": {"type": "string", "minLength": 3, "maxLength": 200},
                         "content": {"type": "string", "minLength": 1, "maxLength": 200000},
                     }, "required": ["file_id", "content"], "additionalProperties": False}),
            ToolSpec(server=SERVER, name="drive_upload", read_only=False,
                     description="Crie um novo arquivo de texto no seu Google Drive (nome e conteúdo). Fica só na sua conta; não compartilha com ninguém.",
                     input_schema={"type": "object", "properties": {
                         "name": {"type": "string", "minLength": 1, "maxLength": 200},
                         "content": {"type": "string", "minLength": 1, "maxLength": 200000},
                     }, "required": ["name", "content"], "additionalProperties": False}),
        ])
    if drive:
        # Docs, Sheets e Slides aceitam a permissão de Drive ou a própria; Tarefas pede a sua.
        for name in google_workspace.names(
                files=prods["drive"] or prods["docs"] or prods["sheets"] or prods["slides"],
                tasks=prods["tasks"]):
            tool = google_workspace.TOOLS[name]
            if tool.read_only or legacy_write or granted:
                available.append(ToolSpec(server=SERVER, name=name, read_only=tool.read_only,
                                          description=tool.description, input_schema=tool.schema))

    def allowed(spec: ToolSpec) -> bool:
        # O filtro final manda: produto ligado pela permissão concedida; escrita
        # exige escopo de escrita (legado usa a flag write_enabled da época).
        product = TOOL_PRODUCTS.get(spec.name)
        if product is None or not prods[product]:
            return False
        if spec.read_only or legacy_write:
            return True
        if spec.name == "email_rascunho":
            return GMAIL_COMPOSE in granted
        return bool(granted)

    return [spec for spec in available if allowed(spec)]


def _file_id(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{3,200}", value) is not None


def _iso_instant(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def drive_arguments(name: str, arguments: dict) -> bool:
    if name in google_workspace.TOOLS:
        return google_workspace.arguments_ok(name, arguments)
    if name == "drive_buscar":
        return (set(arguments) == {"query"} and isinstance(arguments["query"], str)
                and 1 <= len(arguments["query"].strip()) <= 100)
    if name == "drive_ler":
        return set(arguments) == {"file_id"} and _file_id(arguments["file_id"])
    if name == "email_rascunho":
        if set(arguments) != {"to", "subject", "body"}:
            return False
        to, subject, body = arguments["to"], arguments["subject"], arguments["body"]
        return (isinstance(to, str) and re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", to) is not None
                and len(to) <= 254
                and isinstance(subject, str) and 1 <= len(subject.strip()) <= 200
                and "\r" not in subject and "\n" not in subject
                and isinstance(body, str) and 1 <= len(body.strip()) <= 8000)
    if name == "email_organizar":
        if not {"message_id", "action"} <= set(arguments) <= {"message_id", "action", "label", "remove"}:
            return False
        if (not isinstance(arguments["message_id"], str) or not arguments["message_id"].isalnum()
                or len(arguments["message_id"]) > 64):
            return False
        action = arguments["action"]
        if action not in {"arquivar", "marcar_lido", "marcar_nao_lido", "marcador"}:
            return False
        if action == "marcador":
            label = arguments.get("label")
            if not isinstance(label, str) or not 1 <= len(label.strip()) <= 100:
                return False
        if "remove" in arguments and not isinstance(arguments["remove"], bool):
            return False
        return True
    if name == "agenda_criar":
        if not {"summary", "start", "end"} <= set(arguments) <= {
                "summary", "start", "end", "description", "location"}:
            return False
        summary = arguments["summary"]
        if not isinstance(summary, str) or not 1 <= len(summary.strip()) <= 200:
            return False
        start, end = _iso_instant(arguments["start"]), _iso_instant(arguments["end"])
        if start is None or end is None or end <= start:
            return False
        limits = {"description": 2000, "location": 200}
        return all(key not in arguments or (isinstance(arguments[key], str)
                                            and len(arguments[key]) <= limit)
                   for key, limit in limits.items())
    if name == "drive_editar":
        return (set(arguments) == {"file_id", "content"} and _file_id(arguments["file_id"])
                and isinstance(arguments["content"], str) and 1 <= len(arguments["content"]) <= 200000)
    if name == "drive_upload":
        return (set(arguments) == {"name", "content"}
                and isinstance(arguments["name"], str) and 1 <= len(arguments["name"].strip()) <= 200
                and isinstance(arguments["content"], str) and 1 <= len(arguments["content"]) <= 200000)
    return not arguments


def _drive_search(client: httpx.Client, headers: dict, query: str) -> str:
    # Drive usa literais entre aspas simples; escape impede ampliar o filtro (ex.: trashed).
    escaped = query.strip().replace("\\", "\\\\").replace("'", "\\'")
    response = client.get(DRIVE_URL, headers=headers, params={
        "q": f"trashed = false and (name contains '{escaped}' or fullText contains '{escaped}')",
        "pageSize": 20, "orderBy": "modifiedTime desc",
        "fields": "nextPageToken,files(id,name,mimeType,modifiedTime,webViewLink,size)",
    })
    response.raise_for_status()
    payload = response.json()
    files = payload.get("files", [])
    if not isinstance(files, list):
        raise ValueError("Arquivos inválidos.")
    clean = [
        {key: str(item.get(key, ""))[:200] for key in
         ("id", "name", "mimeType", "modifiedTime", "webViewLink")}
        for item in files[:20] if isinstance(item, dict)
    ]
    return json.dumps({"files": clean, "has_more": bool(payload.get("nextPageToken"))},
                      ensure_ascii=False)


def _drive_read(client: httpx.Client, headers: dict, file_id: str) -> str:
    url = f"{DRIVE_URL}/{file_id}"
    metadata = client.get(url, headers=headers, params={"fields": "id,name,mimeType,size,webViewLink,trashed"})
    metadata.raise_for_status()
    info = metadata.json()
    mime = info.get("mimeType")
    if info.get("trashed") or not isinstance(mime, str):
        raise GooglePluginError("Arquivo não encontrado ou na lixeira.")
    if mime in DRIVE_EXPORTS:
        content_url = url + "/export"
        params = {"mimeType": DRIVE_EXPORTS[mime]}
        output_mime = DRIVE_EXPORTS[mime]
    elif mime in DRIVE_MIMES:
        if int(info.get("size", 0)) > MAX_DRIVE_BYTES:
            raise GooglePluginError("Arquivo maior que 6 MB. Baixe-o e envie um trecho no chat.")
        content_url = url
        params = {"alt": "media"}
        output_mime = mime
    else:
        raise GooglePluginError("Este tipo de arquivo não tem leitura de texto no Drive.")
    with client.stream("GET", content_url, headers=headers, params=params) as response:
        response.raise_for_status()
        content = bytearray()
        for chunk in response.iter_bytes():
            content.extend(chunk)
            if len(content) > MAX_DRIVE_BYTES:
                raise GooglePluginError("Arquivo maior que 6 MB. Baixe-o e envie um trecho no chat.")
    if output_mime.startswith("text/") or output_mime == "application/json":
        text = bytes(content).decode("utf-8-sig", "replace")[:7500]
    else:
        text = office.read_text(output_mime, bytes(content), 7500)
    return json.dumps({"name": str(info.get("name", ""))[:200],
                       "url": info.get("webViewLink", ""), "content": text}, ensure_ascii=False)


def _gmail_draft(client: httpx.Client, headers: dict, to: str, subject: str, body: str) -> str:
    message = EmailMessage()
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
    response = client.post(GMAIL_DRAFTS_URL, headers=headers, json={"message": {"raw": raw}})
    response.raise_for_status()
    draft = response.json()
    return json.dumps({"draft_id": draft.get("id", ""), "to": to, "subject": subject,
                       "status": "rascunho criado; não enviado"}, ensure_ascii=False)


def _gmail_label_id(client: httpx.Client, headers: dict, name: str) -> str:
    response = client.get(GMAIL_LABELS_URL, headers=headers)
    response.raise_for_status()
    wanted = name.strip().casefold()
    for label in response.json().get("labels", []):
        if isinstance(label, dict) and str(label.get("name", "")).casefold() == wanted:
            label_id = label.get("id")
            if isinstance(label_id, str) and label_id:
                return label_id
    raise GooglePluginError(f"Não encontrei o marcador '{name}' no Gmail.")


def _gmail_organize(client: httpx.Client, headers: dict, arguments: dict) -> str:
    message_id = arguments["message_id"]
    action = arguments["action"]
    add: list[str] = []
    remove: list[str] = []
    if action == "arquivar":
        remove = ["INBOX"]
    elif action == "marcar_lido":
        remove = ["UNREAD"]
    elif action == "marcar_nao_lido":
        add = ["UNREAD"]
    else:
        label_id = _gmail_label_id(client, headers, arguments["label"])
        if arguments.get("remove"):
            remove = [label_id]
        else:
            add = [label_id]
    response = client.post(f"{GMAIL_URL}/{message_id}/modify", headers=headers,
                           json={"addLabelIds": add, "removeLabelIds": remove})
    response.raise_for_status()
    return json.dumps({"message_id": message_id, "action": action, "status": "ok"},
                      ensure_ascii=False)


def _calendar_create(client: httpx.Client, headers: dict, arguments: dict) -> str:
    event: dict = {
        "summary": arguments["summary"].strip(),
        "start": {"dateTime": arguments["start"]},
        "end": {"dateTime": arguments["end"]},
    }
    if arguments.get("description"):
        event["description"] = arguments["description"]
    if arguments.get("location"):
        event["location"] = arguments["location"]
    # sendUpdates=none: não dispara convites/notificações por e-mail.
    response = client.post(CALENDAR_URL, headers=headers, params={"sendUpdates": "none"}, json=event)
    response.raise_for_status()
    created = response.json()
    return json.dumps({"event_id": created.get("id", ""), "summary": event["summary"],
                       "url": created.get("htmlLink", ""), "status": "evento criado"},
                      ensure_ascii=False)


def _drive_edit(client: httpx.Client, headers: dict, file_id: str, content: str) -> str:
    if len(content.encode("utf-8")) > MAX_WRITE_BYTES:
        raise GooglePluginError("Conteúdo maior que 1 MB.")
    metadata = client.get(f"{DRIVE_URL}/{file_id}", headers=headers,
                          params={"fields": "id,name,mimeType,trashed"})
    metadata.raise_for_status()
    info = metadata.json()
    mime = info.get("mimeType")
    if info.get("trashed"):
        raise GooglePluginError("Arquivo não encontrado ou na lixeira.")
    if mime not in EDITABLE_MIMES:
        raise GooglePluginError("Só edito arquivos de texto (txt, markdown, csv, json). "
                                "Google Docs e binários não são editáveis por aqui.")
    response = client.patch(f"{DRIVE_UPLOAD_URL}/{file_id}",
                            headers={**headers, "Content-Type": mime},
                            params={"uploadType": "media"}, content=content.encode("utf-8"))
    response.raise_for_status()
    return json.dumps({"file_id": file_id, "name": info.get("name", ""), "status": "conteúdo atualizado"},
                      ensure_ascii=False)


def _drive_upload(client: httpx.Client, headers: dict, name: str, content: str) -> str:
    data = content.encode("utf-8")
    if len(data) > MAX_WRITE_BYTES:
        raise GooglePluginError("Conteúdo maior que 1 MB.")
    boundary = "zaizai" + secrets.token_hex(8)
    metadata = json.dumps({"name": name.strip(), "mimeType": "text/plain"}).encode()
    body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n").encode() \
        + metadata + f"\r\n--{boundary}\r\nContent-Type: text/plain\r\n\r\n".encode() \
        + data + f"\r\n--{boundary}--".encode()
    response = client.post(DRIVE_UPLOAD_URL, params={"uploadType": "multipart"},
                           headers={**headers, "Content-Type": f"multipart/related; boundary={boundary}"},
                           content=body)
    response.raise_for_status()
    created = response.json()
    return json.dumps({"file_id": created.get("id", ""), "name": name.strip(),
                       "url": created.get("webViewLink", ""), "status": "arquivo criado"},
                      ensure_ascii=False)


def _access_token(conn: Connection, company_id: UUID, user_id: UUID) -> str:
    row = conn.execute(
        """SELECT access_token, refresh_token, expires_at FROM google_connections
           WHERE company_id = %s AND user_id = %s FOR UPDATE""",
        (company_id, user_id),
    ).fetchone()
    if row is None:
        raise GooglePluginError("Conexão Google removida.")
    key_scope = scope(company_id, user_id)
    if row["expires_at"] > datetime.now(timezone.utc) + timedelta(minutes=1):
        return decrypt_key(key_scope + ":access", row["access_token"])
    configured = configuration()
    if configured is None:
        raise GooglePluginError("Conexão Google não configurada no servidor.")
    try:
        with httpx.Client(timeout=12, trust_env=False) as client:
            response = client.post(TOKEN_URL, data={
                "client_id": configured[0], "client_secret": configured[1],
                "grant_type": "refresh_token",
                "refresh_token": decrypt_key(key_scope + ":refresh", row["refresh_token"]),
            })
            response.raise_for_status()
            updated = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise GooglePluginError("A conexão Google expirou. Reconecte a conta.") from exc
    access = updated.get("access_token")
    if not isinstance(access, str) or not access:
        raise GooglePluginError("A conexão Google expirou. Reconecte a conta.")
    expires = datetime.now(timezone.utc) + timedelta(seconds=max(60, min(int(updated.get("expires_in", 3600)), 86400)))
    conn.execute(
        """UPDATE google_connections SET access_token = %s, expires_at = %s
           WHERE company_id = %s AND user_id = %s""",
        (encrypt_key(key_scope + ":access", access), expires, company_id, user_id),
    )
    return access


def run(conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID,
        name: str, arguments: dict) -> ToolResult:
    result = ToolResult(server=SERVER, tool=name, arguments=arguments, result="")
    available = {spec.name for spec in specs(conn, company_id, user_id, bot_id)}
    if name not in available or not drive_arguments(name, arguments):
        return result.model_copy(update={"error": True, "result": "Ferramenta Google não autorizada."})
    try:
        with conn.transaction():
            token = _access_token(conn, company_id, user_id)
        headers = {"Authorization": f"Bearer {token}"}
        if name in google_workspace.TOOLS:
            return result.model_copy(update={"result": google_workspace.call(
                token, name, arguments)})
        with httpx.Client(timeout=12, trust_env=False, follow_redirects=True, max_redirects=3) as client:
            if name == "drive_buscar":
                return result.model_copy(update={"result": _drive_search(client, headers, arguments["query"])})
            if name == "drive_ler":
                return result.model_copy(update={"result": _drive_read(client, headers, arguments["file_id"])})
            if name == "email_rascunho":
                return result.model_copy(update={"result": _gmail_draft(
                    client, headers, arguments["to"], arguments["subject"], arguments["body"])})
            if name == "email_organizar":
                return result.model_copy(update={"result": _gmail_organize(client, headers, arguments)})
            if name == "agenda_criar":
                return result.model_copy(update={"result": _calendar_create(client, headers, arguments)})
            if name == "drive_editar":
                return result.model_copy(update={"result": _drive_edit(
                    client, headers, arguments["file_id"], arguments["content"])})
            if name == "drive_upload":
                return result.model_copy(update={"result": _drive_upload(
                    client, headers, arguments["name"], arguments["content"])})
            if name == "agenda_consultar":
                now = datetime.now(timezone.utc)
                response = client.get(CALENDAR_URL, headers=headers, params={
                    "timeMin": now.isoformat(), "timeMax": (now + timedelta(days=7)).isoformat(),
                    "singleEvents": "true", "orderBy": "startTime", "maxResults": 10,
                    "fields": "items(id,summary,start,end,htmlLink),timeZone",
                })
                response.raise_for_status()
                events = response.json().get("items", [])
                data = [{"title": item.get("summary", "(sem título)"),
                         "start": item.get("start", {}), "end": item.get("end", {}),
                         "url": item.get("htmlLink", "")} for item in events[:10]]
            else:
                response = client.get(GMAIL_URL, headers=headers, params={
                    "q": "in:inbox newer_than:14d", "maxResults": 10,
                })
                response.raise_for_status()
                data = []
                for item in response.json().get("messages", [])[:10]:
                    message_id = item.get("id", "")
                    if not isinstance(message_id, str) or not message_id.isalnum():
                        continue
                    message = client.get(f"{GMAIL_URL}/{message_id}", headers=headers,
                                         params={"format": "metadata",
                                                 "metadataHeaders": ["Subject", "From", "Date"]})
                    message.raise_for_status()
                    meta = message.json()
                    fields = {h["name"].lower(): h["value"] for h in meta.get("payload", {}).get("headers", [])
                              if h.get("name", "").lower() in {"subject", "from", "date"}}
                    data.append({"id": message_id, "subject": fields.get("subject", ""),
                                 "from": fields.get("from", ""),
                                 "date": fields.get("date", ""), "snippet": meta.get("snippet", "")[:300]})
        return result.model_copy(update={"result": json.dumps(data, ensure_ascii=False)[:6000]})
    except (httpx.HTTPError, ValueError, KeyError, GooglePluginError, office.OfficeError,
            google_workspace.WorkspaceError) as exc:
        return result.model_copy(update={"error": True,
                                          "result": str(exc) if isinstance(
                                              exc, (GooglePluginError, google_workspace.WorkspaceError))
                                          else "Não consegui falar com o Google agora."})
