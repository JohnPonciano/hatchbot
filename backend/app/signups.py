"""Pedidos de cadastro com aprovação da equipe do ZaiZai.

Na página inicial, quem quer usar o ZaiZai deixa e-mail, nome, telefone, empresa (opcional) e por onde
conheceu. O pedido entra na fila da Plataforma. Um super admin aprova ou recusa:

- aprovar cria a empresa e o convite de administrador (vale 72 h). O link aparece na
  Plataforma para copiar e, se o SMTP estiver configurado, também vai por e-mail;
- recusar só fecha o pedido. A pessoa não é avisada.

A resposta pública é sempre a mesma, exista conta ou não, para não revelar quem já usa.
"""

import logging
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import StringConstraints, field_validator

from . import platform, trial
from .db import Connection
from .enterprise import Email, EnterpriseInput, InviteInput, create_workspace, issue_invite
from .enterprise import audit as workspace_audit
from .registration import MailSettings, count_request, email_address, mail_settings, send_mail

logger = logging.getLogger(__name__)

SOURCES: dict[str, str] = {
    "instagram": "Instagram",
    "linkedin": "LinkedIn",
    "tiktok": "TikTok",
    "youtube": "YouTube",
    "google": "Google",
    "indicacao": "Indicação",
    "evento": "Evento",
    "outro": "Outro",
}
Source = Literal["instagram", "linkedin", "tiktok", "youtube", "google", "indicacao", "evento", "outro"]


def requests_enabled() -> bool:
    from .platform import bool_setting

    return bool_setting("signup_requests_enabled", "DOT_SIGNUP_REQUESTS", True)


class SignupRequest(EnterpriseInput):
    email: Email
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    phone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=25)]
    company: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""
    source: Source
    source_detail: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""

    @field_validator("email")
    @classmethod
    def validate_address(cls, value: str) -> str:
        email_address(value)
        return value

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        if any(char not in "+()- 0123456789" for char in value) or not 8 <= sum(
            char.isdigit() for char in value
        ) <= 15 or value.count("+") > 1 or ("+" in value and not value.startswith("+")):
            raise ValueError("Informe um telefone válido, com DDD.")
        return value


class SignupError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def submit(conn: Connection, payload: SignupRequest, client_ip: str) -> bool:
    """Guarda o pedido. Não diz se o e-mail já tem conta: a resposta é sempre igual."""
    with conn.transaction():
        conn.execute("DELETE FROM registration_limits WHERE expires_at <= clock_timestamp()")
        if not count_request(conn, f"signup-ip:{client_ip}", 10, 3600):
            raise SignupError(429, "Muitos pedidos daqui. Tente de novo mais tarde.")
        if not count_request(conn, f"signup-email:{payload.email}", 3, 3600):
            return False
        if conn.execute("SELECT 1 FROM users WHERE email = %s", (payload.email,)).fetchone():
            return False
        inserted = conn.execute(
            """INSERT INTO signup_requests (email, name, phone, company, source, source_detail)
               VALUES (%s, %s, %s, %s, %s, %s)
               ON CONFLICT (email) WHERE status = 'pending' DO NOTHING RETURNING id""",
            (
                payload.email,
                payload.name,
                payload.phone,
                payload.company or None,
                payload.source,
                payload.source_detail or None,
            ),
        ).fetchone()
        if inserted:
            return True
        conn.execute(
            """UPDATE signup_requests SET name = %s, phone = %s, company = %s,
                   source = %s, source_detail = %s, created_at = clock_timestamp()
               WHERE email = %s AND status = 'pending'""",
            (payload.name, payload.phone, payload.company or None, payload.source,
             payload.source_detail or None, payload.email),
        )
        return False


COLUMNS = """s.id, s.email, s.name, s.phone, s.company, s.source, s.source_detail, s.status,
    s.created_at, s.decided_at, s.company_id, d.name AS decided_by"""


def listing(conn: Connection, status: str) -> list[dict[str, Any]]:
    return conn.execute(
        f"""SELECT {COLUMNS} FROM signup_requests s LEFT JOIN users d ON d.id = s.decided_by
            WHERE s.status = %s
            ORDER BY CASE WHEN s.status = 'pending' THEN s.created_at END,
                     s.decided_at DESC NULLS LAST, s.created_at DESC
            LIMIT 300""",
        (status,),
    ).fetchall()



def pending(conn: Connection, request_id: UUID) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM signup_requests WHERE id = %s FOR UPDATE", (request_id,)
    ).fetchone()
    if row is None:
        raise SignupError(404, "Pedido de cadastro não encontrado.")
    if row["status"] != "pending":
        raise SignupError(409, "Esse pedido já foi avaliado.")
    return row


def approve(
    conn: Connection, actor_id: UUID, request_id: UUID, company: str, base_url: str
) -> dict[str, Any]:
    """Cria a empresa e o convite do administrador. Devolve o link (só desta vez)."""
    row = pending(conn, request_id)
    # Aprovar cria uma empresa nova: o e-mail pode já ter conta em outra (login escolhe).
    name = (company or row["company"] or f"Empresa de {row['name']}")[:100]
    company_id = create_workspace(conn, name)
    trial.start(conn, company_id)
    workspace_audit(conn, company_id, None, "workspace_created", name)
    invite = issue_invite(conn, company_id, None, InviteInput(email=row["email"], role="admin"))
    conn.execute(
        """UPDATE signup_requests SET status = 'approved', company_id = %s, decided_by = %s,
               decided_at = clock_timestamp() WHERE id = %s""",
        (company_id, actor_id, request_id),
    )
    platform.audit(conn, actor_id, company_id, "signup.approved", f"{row['email']} · {name}")
    link = f"{base_url.rstrip('/')}/#convite={invite.token}"
    return {
        "email": row["email"],
        "name": row["name"],
        "company": name,
        "company_id": company_id,
        "link": link,
        "expires_at": invite.expires_at,
    }


def reject(conn: Connection, actor_id: UUID, request_id: UUID) -> None:
    row = pending(conn, request_id)
    conn.execute(
        """UPDATE signup_requests SET status = 'rejected', decided_by = %s,
               decided_at = clock_timestamp() WHERE id = %s""",
        (actor_id, request_id),
    )
    platform.audit(conn, actor_id, None, "signup.rejected", row["email"])


def welcome_mail() -> MailSettings | None:
    """Configuração de e-mail, se houver. Sem provedor, o link fica só na Plataforma."""
    try:
        return mail_settings()
    except (KeyError, ValueError):
        return None


def send_welcome(settings: MailSettings, approved: dict[str, Any]) -> bool:
    first = approved["name"].split()[0] if approved["name"].split() else approved["name"]
    return send_mail(
        settings,
        approved["email"],
        "Seu acesso ao ZaiZai foi aprovado",
        f"Oi, {first}!\n\n"
        f"Seu cadastro no ZaiZai foi aprovado. Abra o link para criar sua senha e entrar no "
        f"workspace {approved['company']}. Ele vale por 72 horas.\n\n"
        f"{approved['link']}\n\n"
        "Se você não pediu este acesso, pode ignorar esta mensagem.",
        action_url=approved["link"],
        action_label="Criar minha senha e entrar",
    )


def send_member_invite(settings: MailSettings, email: str, company: str, role: str, link: str) -> bool:
    role_name = "administrador" if role == "admin" else "membro"
    return send_mail(
        settings, email, f"Convite para entrar em {company} no ZaiZai",
        f"Você foi convidado para entrar em {company} como {role_name} no ZaiZai.\n\n"
        "Abra o link para escolher seu nome e criar sua senha. Ele vale por 72 horas.\n\n"
        f"{link}\n\n"
        "Se não esperava este convite, pode ignorar esta mensagem.",
        action_url=link,
        action_label="Aceitar convite",
    )


def send_received(settings: MailSettings, email: str, name: str) -> bool:
    first = name.split()[0]
    return send_mail(
        settings, email, "Recebemos seu pedido de acesso ao ZaiZai",
        f"Oi, {first}!\n\nRecebemos seu pedido de acesso ao ZaiZai. "
        "Nossa equipe vai avaliar as informações enviadas. "
        "Se o pedido for aprovado, enviaremos outro e-mail com um convite para criar sua senha.\n\n"
        "Você não precisa fazer nada enquanto aguarda. Se não pediu acesso, ignore esta mensagem.",
    )
