"""Google Agenda, Gmail e Drive: OAuth por pessoa, leitura limitada e permissão por Zaibot."""

import hashlib
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlsplit
from uuid import UUID

import httpx

from .db import Connection
from . import office
from .providers import ToolResult, ToolSpec
from .secret_store import decrypt_key, encrypt_key

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GMAIL_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
CALENDAR_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
DRIVE_URL = "https://www.googleapis.com/drive/v3/files"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
MAX_DRIVE_BYTES = 6 * 1024 * 1024
DRIVE_EXPORTS = {
    "application/vnd.google-apps.document": "text/plain",
    "application/vnd.google-apps.spreadsheet": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.google-apps.presentation": "text/plain",
}
DRIVE_MIMES = {
    "text/plain", "text/markdown", "text/csv", "application/json", "application/pdf",
    office.DOCX, office.XLSX, office.PPTX,
}
SCOPES = (
    "openid", "email",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/calendar.events.readonly",
    DRIVE_SCOPE,
)
SERVER = "Google pessoal"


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


def start(conn: Connection, company_id: UUID, user_id: UUID) -> str:
    configured = configuration()
    if configured is None:
        raise GooglePluginError("Configure GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET e GOOGLE_REDIRECT_URI.")
    state = secrets.token_urlsafe(32)
    conn.execute(
        """INSERT INTO google_oauth_states (state_hash, company_id, user_id, expires_at)
           VALUES (%s, %s, %s, clock_timestamp() + interval '10 minutes')""",
        (hashlib.sha256(state.encode()).hexdigest(), company_id, user_id),
    )
    client_id, _, redirect = configured
    return AUTH_URL + "?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect, "response_type": "code",
        "scope": " ".join(SCOPES), "access_type": "offline",
        "prompt": "consent", "state": state,
    })


def finish(conn: Connection, company_id: UUID, user_id: UUID, state: str, code: str) -> None:
    configured = configuration()
    if configured is None or not state or not code or len(state) > 200 or len(code) > 4096:
        raise GooglePluginError("Conexão Google indisponível ou expirada.")
    row = conn.execute(
        """DELETE FROM google_oauth_states WHERE state_hash = %s AND company_id = %s
           AND user_id = %s AND expires_at > clock_timestamp() RETURNING state_hash""",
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
            if not isinstance(tokens, dict) or not set(SCOPES).issubset(set(tokens.get("scope", "").split())):
                raise GooglePluginError("O Google não concedeu as permissões de leitura solicitadas.")
            access = tokens.get("access_token")
            refresh = tokens.get("refresh_token")
            if not isinstance(access, str) or not isinstance(refresh, str) or not access or not refresh:
                raise GooglePluginError("O Google não devolveu uma conexão renovável. Tente novamente.")
            identity = client.get(USERINFO_URL, headers={"Authorization": f"Bearer {access}"})
            identity.raise_for_status()
            email = identity.json().get("email")
            if not isinstance(email, str) or not email or len(email) > 320:
                raise GooglePluginError("Não foi possível identificar a conta Google.")
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise GooglePluginError("Falha ao conectar ao Google. Tente novamente.") from exc
    expires = datetime.now(timezone.utc) + timedelta(seconds=max(60, min(int(tokens.get("expires_in", 3600)), 86400)))
    key_scope = scope(company_id, user_id)
    conn.execute(
        """INSERT INTO google_connections
           (company_id, user_id, email, access_token, refresh_token, expires_at, drive_enabled)
           VALUES (%s, %s, %s, %s, %s, %s, true)
           ON CONFLICT (company_id, user_id) DO UPDATE SET
             email = EXCLUDED.email, access_token = EXCLUDED.access_token,
             refresh_token = EXCLUDED.refresh_token, expires_at = EXCLUDED.expires_at,
             drive_enabled = true,
             connected_at = clock_timestamp()""",
        (company_id, user_id, email, encrypt_key(key_scope + ":access", access),
         encrypt_key(key_scope + ":refresh", refresh), expires),
    )
    # Reautorizar não concede automaticamente novos Zaibots.
    conn.execute(
        "DELETE FROM google_bot_access WHERE company_id = %s AND user_id = %s",
        (company_id, user_id),
    )
    conn.commit()


def status(conn: Connection, company_id: UUID, user_id: UUID) -> dict:
    row = conn.execute(
        "SELECT email, drive_enabled FROM google_connections WHERE company_id = %s AND user_id = %s",
        (company_id, user_id),
    ).fetchone()
    access = conn.execute(
        "SELECT bot_id FROM google_bot_access WHERE company_id = %s AND user_id = %s",
        (company_id, user_id),
    ).fetchall() if row else []
    return {"configured": configuration() is not None, "connected": row is not None,
            "email": row["email"] if row else None,
            "drive_enabled": bool(row and row["drive_enabled"]),
            "bot_ids": [str(item["bot_id"]) for item in access]}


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


def grant(conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID, enabled: bool) -> None:
    owned = conn.execute(
        "SELECT 1 FROM bots WHERE company_id = %s AND user_id = %s AND id = %s",
        (company_id, user_id, bot_id),
    ).fetchone()
    if owned is None:
        raise GooglePluginError("Zaibot não encontrado nesta conta.")
    if enabled:
        row = conn.execute(
            """INSERT INTO google_bot_access (company_id, user_id, bot_id)
               SELECT company_id, user_id, %s FROM google_connections
               WHERE company_id = %s AND user_id = %s
               ON CONFLICT DO NOTHING RETURNING bot_id""",
            (bot_id, company_id, user_id),
        ).fetchone()
        if row is None and not conn.execute(
            "SELECT 1 FROM google_connections WHERE company_id = %s AND user_id = %s",
            (company_id, user_id),
        ).fetchone():
            raise GooglePluginError("Conecte sua conta Google primeiro.")
    else:
        conn.execute(
            "DELETE FROM google_bot_access WHERE company_id = %s AND user_id = %s AND bot_id = %s",
            (company_id, user_id, bot_id),
        )
    conn.commit()


def specs(conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID) -> list[ToolSpec]:
    enabled = conn.execute(
        "SELECT 1 FROM google_bot_access WHERE company_id = %s AND user_id = %s AND bot_id = %s",
        (company_id, user_id, bot_id),
    ).fetchone()
    if enabled is None:
        return []
    available = [
        ToolSpec(server=SERVER, name="agenda_consultar", read_only=True,
                 description="Leia até 10 compromissos da Agenda Google dos próximos 7 dias. Nunca crie eventos.",
                 input_schema={"type": "object", "properties": {}}),
        ToolSpec(server=SERVER, name="email_consultar", read_only=True,
                 description="Leia assunto, remetente, data e resumo de até 10 e-mails recentes da caixa de entrada.",
                 input_schema={"type": "object", "properties": {}}),
    ]
    drive = conn.execute(
        """SELECT drive_enabled FROM google_connections
           WHERE company_id = %s AND user_id = %s""",
        (company_id, user_id),
    ).fetchone()
    if drive and drive["drive_enabled"]:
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
    return available


def drive_arguments(name: str, arguments: dict) -> bool:
    if name == "drive_buscar":
        return (set(arguments) == {"query"} and isinstance(arguments["query"], str)
                and 1 <= len(arguments["query"].strip()) <= 100)
    if name == "drive_ler":
        return (set(arguments) == {"file_id"} and isinstance(arguments["file_id"], str)
                and re.fullmatch(r"[A-Za-z0-9_-]{3,200}", arguments["file_id"]) is not None)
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
        token = _access_token(conn, company_id, user_id)
        headers = {"Authorization": f"Bearer {token}"}
        with httpx.Client(timeout=12, trust_env=False, follow_redirects=True, max_redirects=3) as client:
            if name == "drive_buscar":
                return result.model_copy(update={"result": _drive_search(client, headers, arguments["query"])})
            if name == "drive_ler":
                return result.model_copy(update={"result": _drive_read(client, headers, arguments["file_id"])})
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
                    data.append({"subject": fields.get("subject", ""), "from": fields.get("from", ""),
                                 "date": fields.get("date", ""), "snippet": meta.get("snippet", "")[:300]})
        return result.model_copy(update={"result": json.dumps(data, ensure_ascii=False)[:6000]})
    except (httpx.HTTPError, ValueError, KeyError, GooglePluginError, office.OfficeError) as exc:
        return result.model_copy(update={"error": True,
                                          "result": str(exc) if isinstance(exc, GooglePluginError)
                                          else "Não consegui consultar o Google agora."})
