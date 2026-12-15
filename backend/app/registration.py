import logging
import os
import secrets
import smtplib
import ssl
from html import escape
from dataclasses import dataclass, field
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.message import EmailMessage
from typing import Annotated, Literal
from urllib.parse import urlsplit

import httpx
from pydantic import StringConstraints, field_validator

from .auth import demo_mode, hash_password, token_hash
from .db import Connection
from .enterprise import (
    Email,
    EnterpriseInput,
    InviteToken,
    WorkspaceError,
    audit,
    create_workspace,
)

logger = logging.getLogger(__name__)


def email_address(value: str) -> Address:
    try:
        address = Address(addr_spec=value)
        if not value.isascii() or address.addr_spec != value:
            raise ValueError("Endereço inválido.")
    except (ValueError, HeaderParseError) as exc:
        raise ValueError("Informe um endereço de e-mail válido.") from exc
    return address


class RegistrationRequest(EnterpriseInput):
    email: Email

    @field_validator("email")
    @classmethod
    def validate_address(cls, value: str) -> str:
        email_address(value)
        return value


class WorkspaceSignup(EnterpriseInput):
    company: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    password: Annotated[str, StringConstraints(min_length=12, max_length=256)]


class RegistrationAcceptance(WorkspaceSignup, InviteToken):
    pass


class LocalRegistration(WorkspaceSignup, RegistrationRequest):
    pass


@dataclass(frozen=True)
class RegistrationSettings:
    public_url: str
    host: str
    port: int
    sender: Address
    security: Literal["starttls", "tls"]
    username: str
    password: str = field(repr=False)


@dataclass(frozen=True)
class SendGridSettings:
    public_url: str
    sender: Address
    api_key: str = field(repr=False)


MailSettings = RegistrationSettings | SendGridSettings


def registration_enabled() -> bool:
    from .platform import bool_setting

    return bool_setting("registration_enabled", "DOT_SIGNUP_ENABLED", False)


def mail_settings() -> MailSettings:
    """Provedor definido na Plataforma (ou automático): SendGrid primeiro, SMTP legado.

    Chaves/host continuam no ambiente; o painel só escolhe o provedor, o remetente
    (mail_from) e a URL pública (public_url), com o ambiente como fallback.
    """
    from .platform import get_setting_cached

    provider_pref = get_setting_cached("email_provider") or "auto"
    if provider_pref == "off":
        raise ValueError("Envio de e-mail desligado na Plataforma.")
    api_key = os.getenv("DOT_SENDGRID_API_KEY", "").strip()
    host = os.getenv("DOT_SMTP_HOST", "").strip()
    if provider_pref == "sendgrid" and not api_key:
        raise ValueError("Configure DOT_SENDGRID_API_KEY no servidor.")
    if provider_pref == "smtp" and not host:
        raise ValueError("Configure DOT_SMTP_HOST no servidor.")
    if provider_pref == "auto" and not (api_key or host):
        raise ValueError("Configure DOT_SENDGRID_API_KEY ou DOT_SMTP_HOST no servidor.")
    public_url = (get_setting_cached("public_url") or os.getenv("DOT_PUBLIC_URL", "")).strip().rstrip("/")
    try:
        endpoint = urlsplit(public_url)
        endpoint.port
    except ValueError:
        raise ValueError("Configure DOT_PUBLIC_URL com o endereço público do ZaiZai.") from None
    if (
        not endpoint.hostname
        or any(char.isspace() for char in public_url)
        or endpoint.username
        or endpoint.password
        or endpoint.path
        or endpoint.query
        or endpoint.fragment
    ):
        raise ValueError("Configure DOT_PUBLIC_URL com o endereço público do ZaiZai.")
    if endpoint.scheme == "https":
        if os.getenv("COOKIE_SECURE") != "1" or demo_mode():
            raise ValueError("O envio em produção exige COOKIE_SECURE=1 e DOT_DEMO_MODE=0.")
    elif not (
        demo_mode()
        and endpoint.scheme == "http"
        and endpoint.hostname in {"127.0.0.1", "localhost", "::1"}
    ):
        raise ValueError("Configure DOT_PUBLIC_URL com HTTPS.")
    if api_key and provider_pref in ("auto", "sendgrid"):
        if (not api_key.startswith("SG.") or not api_key.isascii()
                or any(char.isspace() for char in api_key)):
            raise ValueError("Confira o formato de DOT_SENDGRID_API_KEY.")
        return SendGridSettings(
            public_url,
            mail_sender("DOT_MAIL_FROM", "DOT_SMTP_FROM", get_setting_cached("mail_from")),
            api_key,
        )
    security_setting = os.getenv("DOT_SMTP_SECURITY", "starttls").strip().lower()
    security: Literal["starttls", "tls"]
    if security_setting == "starttls":
        security = "starttls"
    elif security_setting == "tls":
        security = "tls"
    else:
        raise ValueError("Use starttls ou tls em DOT_SMTP_SECURITY.")
    try:
        port = int(os.getenv("DOT_SMTP_PORT", "").strip() or ("465" if security == "tls" else "587"))
    except ValueError:
        raise ValueError("Confira a porta em DOT_SMTP_PORT.") from None
    username = os.getenv("DOT_SMTP_USER", "")
    password = os.getenv("DOT_SMTP_PASSWORD", "")
    if (
        not 1 <= port <= 65535
        or bool(username) != bool(password)
        or not username.isascii()
        or not password.isascii()
        or any(char in username + password for char in "\r\n")
    ):
        raise ValueError("Confira DOT_SMTP_PORT, DOT_SMTP_USER e DOT_SMTP_PASSWORD.")
    return RegistrationSettings(
        public_url,
        host,
        port,
        mail_sender("DOT_SMTP_FROM", "DOT_MAIL_FROM", get_setting_cached("mail_from")),
        security,
        username,
        password,
    )


def mail_sender(primary: str, legacy: str, override: str | None = None) -> Address:
    raw = (override or "").strip() or os.getenv(primary, "").strip() or os.getenv(legacy, "").strip()
    try:
        message = EmailMessage()
        message["From"] = raw
        header = message["From"]
        if not header.defects and len(header.addresses) == 1:
            sender = header.addresses[0]
            if sender.username and sender.domain:
                email_address(sender.addr_spec)
                return sender
    except (ValueError, HeaderParseError):
        pass
    raise ValueError(f"Configure um remetente verificado em {primary}.")


def mail_status() -> dict[str, str | None]:
    try:
        settings = mail_settings()
    except ValueError as exc:
        return {"provider": None, "issue": str(exc)}
    return {"provider": "SendGrid" if isinstance(settings, SendGridSettings) else "SMTP", "issue": None}


def registration_settings() -> MailSettings:
    if not registration_enabled():
        raise WorkspaceError(404, "Cadastro de empresas por convite.")
    try:
        return mail_settings()
    except (KeyError, ValueError) as exc:
        logger.warning("Cadastro público indisponível: %s", type(exc).__name__)
        raise WorkspaceError(
            503, "O cadastro de empresas está temporariamente indisponível."
        ) from exc


def send_mail(
    settings: MailSettings, email: str, subject: str, body: str,
    action_url: str | None = None,
) -> bool:
    try:
        recipient = email_address(email)
    except ValueError:
        logger.warning("E-mail do ZaiZai ignorado: destinatário incompatível com o provedor.")
        return False
    subject = " ".join(subject.split())
    message = EmailMessage()
    message["From"] = settings.sender
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    paragraphs = "".join(
        f"<p style='margin:0 0 18px;line-height:1.6'>{escape(part).replace(chr(10), '<br>')}</p>"
        for part in body.split("\n\n")
    )
    action = (
        f"<p><a href='{escape(action_url, quote=True)}' style='display:inline-block;"
        "padding:13px 20px;background:#4e49cf;color:#fff;border-radius:9px;"
        "text-decoration:none;font-weight:700'>Abrir no ZaiZai</a></p>"
        if action_url and action_url.startswith(settings.public_url + "/#") else ""
    )
    message.add_alternative(
        "<!doctype html><html lang='pt-BR'><head><meta charset='utf-8'></head>"
        "<body style='margin:0;padding:28px 12px;background:#f5f6fa;color:#192235;"
        "font-family:Arial,sans-serif'><main style='max-width:560px;margin:auto;"
        "background:#fff;border:1px solid #e5e8ef;border-radius:16px;padding:32px'>"
        "<div style='font-size:22px;font-weight:700;margin-bottom:26px'>ZaiZai</div>"
        f"<h1 style='font-size:20px;margin:0 0 24px'>{escape(subject)}</h1>{paragraphs}{action}"
        "<footer style='border-top:1px solid #e5e8ef;padding-top:18px;margin-top:28px;"
        "color:#657086;font-size:12px'>Mensagem automática do ZaiZai. "
        "Não responda a este e-mail.</footer></main></body></html>",
        subtype="html",
    )
    if isinstance(settings, SendGridSettings):
        try:
            with httpx.Client(timeout=10, trust_env=False) as client:
                response = client.post(
                    "https://api.sendgrid.com/v3/mail/send",
                    headers={"Authorization": f"Bearer {settings.api_key}"},
                    json={
                        "personalizations": [{"to": [{"email": recipient.addr_spec}], "subject": subject}],
                        "from": {"email": settings.sender.addr_spec, "name": settings.sender.display_name or "ZaiZai"},
                        "content": [
                            {"type": "text/plain", "value": body},
                            {"type": "text/html", "value": message.get_body(
                                preferencelist=("html",)
                            ).get_content()},
                        ],
                        "tracking_settings": {
                            "click_tracking": {"enable": False},
                            "open_tracking": {"enable": False},
                        },
                    },
                )
        except httpx.HTTPError as exc:
            logger.warning("Falha de transporte na API SendGrid: %s", type(exc).__name__)
            return False
        if response.status_code != 202:
            logger.warning("API SendGrid rejeitou o e-mail (HTTP %s).", response.status_code)
            return False
        return True
    tls = ssl.create_default_context()
    try:
        smtp: smtplib.SMTP
        if settings.security == "tls":
            smtp = smtplib.SMTP_SSL(settings.host, settings.port, context=tls, timeout=10)
        else:
            smtp = smtplib.SMTP(settings.host, settings.port, timeout=10)
        with smtp:
            if settings.security == "starttls":
                smtp.starttls(context=tls)
            if settings.username:
                smtp.login(settings.username, settings.password)
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        logger.warning("Falha no envio de e-mail do Dot: %s", type(exc).__name__)
        return False
    return True


def send_registration_email(settings: MailSettings, email: str, token: str) -> None:
    send_mail(
        settings,
        email,
        "Confirme seu e-mail para criar um workspace no Dot",
        "Abra o link para criar seu workspace no Dot. Ele expira em uma hora.\n\n"
        f"{settings.public_url}/#cadastro={token}\n\n"
        "Se você não solicitou este cadastro, pode ignorar esta mensagem.",
        action_url=f"{settings.public_url}/#cadastro={token}",
    )


def count_request(conn: Connection, subject: str, limit: int, seconds: int) -> bool:
    row = conn.execute(
        """INSERT INTO registration_limits (subject_hash, expires_at, attempts)
           VALUES (%s, statement_timestamp() + %s * interval '1 second', 1)
           ON CONFLICT (subject_hash) DO UPDATE SET
               attempts = CASE WHEN registration_limits.expires_at <= statement_timestamp()
                   THEN 1 ELSE registration_limits.attempts + 1 END,
               expires_at = CASE WHEN registration_limits.expires_at <= statement_timestamp()
                   THEN excluded.expires_at ELSE registration_limits.expires_at END
           WHERE registration_limits.expires_at <= statement_timestamp()
              OR registration_limits.attempts < %s
           RETURNING attempts""",
        (token_hash(subject), seconds, limit),
    ).fetchone()
    return row is not None


def request_registration(
    conn: Connection, payload: RegistrationRequest, client_ip: str
) -> str | None:
    with conn.transaction():
        conn.execute("DELETE FROM registration_limits WHERE expires_at <= clock_timestamp()")
        conn.execute("DELETE FROM company_registrations WHERE expires_at <= clock_timestamp()")
        if not count_request(conn, f"registration-ip:{client_ip}", 20, 3600):
            raise WorkspaceError(429, "Muitas tentativas de cadastro. Tente novamente mais tarde.")
        if conn.execute("SELECT 1 FROM users WHERE email = %s", (payload.email,)).fetchone():
            return None
        if not count_request(conn, f"registration-email-cooldown:{payload.email}", 1, 120):
            return None
        if not count_request(conn, f"registration-email-hour:{payload.email}", 4, 3600):
            return None

        token = secrets.token_urlsafe(32)
        conn.execute(
            """INSERT INTO company_registrations (token_hash, email, expires_at)
               VALUES (%s, %s, clock_timestamp() + interval '1 hour')""",
            (token_hash(token), payload.email),
        )
        return token


def local_registration_available(conn: Connection, hostname: str | None) -> bool:
    if (
        os.getenv("DOT_LOCAL_SIGNUP") != "1" or registration_enabled()
        or os.getenv("DOT_PUBLIC_URL", "").strip()
        or hostname not in {"localhost", "127.0.0.1", "::1"}
    ):
        return False
    return conn.execute("SELECT 1 FROM companies WHERE NOT is_demo LIMIT 1").fetchone() is None


def create_workspace_owner(conn: Connection, payload: WorkspaceSignup, email: str) -> None:
    # Unicidade global do cadastro público preservada por lock + checagem: o índice é
    # por empresa (para a linha-sombra do super admin), então não dá para mirar nele.
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (email,))
    if conn.execute("SELECT 1 FROM users WHERE email = %s", (email,)).fetchone():
        raise WorkspaceError(409, "Este cadastro não pôde ser concluído. Tente entrar com seu e-mail.")
    company_id = create_workspace(conn, payload.company)
    user = conn.execute(
        """INSERT INTO users (id, company_id, email, name, password_hash, role)
           VALUES (gen_random_uuid(), %s, %s, %s, %s, 'admin')
           ON CONFLICT (company_id, email) DO NOTHING RETURNING id""",
        (company_id, email, payload.name, hash_password(payload.password)),
    ).fetchone()
    if not user:
        raise WorkspaceError(409, "Este cadastro não pôde ser concluído. Tente entrar com seu e-mail.")
    audit(conn, company_id, user["id"], "workspace_created", payload.company)


def complete_local_registration(
    conn: Connection, payload: LocalRegistration, hostname: str | None
) -> None:
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(814061221)")
        if not local_registration_available(conn, hostname):
            raise WorkspaceError(404, "O cadastro inicial está indisponível. Entre ou use um convite.")
        create_workspace_owner(conn, payload, payload.email)


def complete_registration(conn: Connection, payload: RegistrationAcceptance) -> str:
    with conn.transaction():
        registration = conn.execute(
            """SELECT email FROM company_registrations
               WHERE token_hash = %s AND expires_at > clock_timestamp() FOR UPDATE""",
            (token_hash(payload.token),),
        ).fetchone()
        if not registration:
            raise WorkspaceError(
                404, "O link de cadastro expirou ou já foi usado. Solicite um novo."
            )
        email = registration["email"]
        create_workspace_owner(conn, payload, email)
        conn.execute(
            "DELETE FROM company_registrations WHERE token_hash = %s", (token_hash(payload.token),)
        )
        return email
