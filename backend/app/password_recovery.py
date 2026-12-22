"""Recuperação de senha por link de uso único, sem revelar contas existentes."""

import secrets
from typing import Annotated

from pydantic import StringConstraints, field_validator

from .auth import demo_mode, hash_password, token_hash
from .db import Connection
from .enterprise import Email, EnterpriseInput, InviteToken, WorkspaceError
from .registration import MailSettings, count_request, email_address, send_mail

RESET_MINUTES = 30


class ResetRequest(EnterpriseInput):
    email: Email

    @field_validator("email")
    @classmethod
    def validate_address(cls, value: str) -> str:
        email_address(value)
        return value


class ResetAcceptance(InviteToken):
    password: Annotated[str, StringConstraints(min_length=12, max_length=256)]


def request(conn: Connection, payload: ResetRequest, client_ip: str) -> str | None:
    """Restringe abuso por IP/e-mail; não distingue conta inexistente, demo ou suspensa."""
    with conn.transaction():
        conn.execute("DELETE FROM registration_limits WHERE expires_at <= clock_timestamp()")
        conn.execute("DELETE FROM password_reset_tokens WHERE expires_at <= clock_timestamp()")
        if not count_request(conn, f"reset-ip:{client_ip}", 10, 3600):
            raise WorkspaceError(429, "Muitas tentativas. Tente novamente mais tarde.")
        if not count_request(conn, f"reset-email:{payload.email}", 3, 3600):
            return None
        row = conn.execute(
            """SELECT u.id FROM users u JOIN companies c ON c.id = u.company_id
               WHERE u.email = %s AND u.disabled_at IS NULL AND NOT u.is_space
                 AND c.suspended_at IS NULL AND (NOT c.is_demo OR %s)""",
            (payload.email, demo_mode()),
        ).fetchone()
        if row is None:
            return None
        token = secrets.token_urlsafe(32)
        conn.execute("DELETE FROM password_reset_tokens WHERE user_id = %s", (row["id"],))
        conn.execute(
            """INSERT INTO password_reset_tokens (token_hash, user_id, expires_at)
               VALUES (%s, %s, clock_timestamp() + %s * interval '1 minute')""",
            (token_hash(token), row["id"], RESET_MINUTES),
        )
        return token


def accept(conn: Connection, payload: ResetAcceptance) -> None:
    with conn.transaction():
        row = conn.execute(
            """SELECT r.user_id FROM password_reset_tokens r
               JOIN users u ON u.id = r.user_id JOIN companies c ON c.id = u.company_id
               WHERE r.token_hash = %s AND r.expires_at > clock_timestamp()
                 AND u.disabled_at IS NULL AND c.suspended_at IS NULL
                 AND (NOT c.is_demo OR %s) FOR UPDATE OF r, u""",
            (token_hash(payload.token), demo_mode()),
        ).fetchone()
        if row is None:
            raise WorkspaceError(404, "Este link expirou ou já foi usado. Solicite outro.")
        conn.execute(
            """UPDATE users SET password_hash = %s, must_change_password = false,
                   password_expires_at = NULL WHERE id = %s""",
            (hash_password(payload.password), row["user_id"]),
        )
        conn.execute("DELETE FROM password_reset_tokens WHERE user_id = %s", (row["user_id"],))
        conn.execute("DELETE FROM sessions WHERE user_id = %s", (row["user_id"],))


def send_reset(settings: MailSettings, email: str, token: str) -> bool:
    return send_mail(
        settings, email, "Redefina sua senha do ZaiZai",
        f"Recebemos um pedido para redefinir sua senha. Abra o link abaixo e escolha uma nova senha.\n"
        f"Ele vale por {RESET_MINUTES} minutos e só pode ser usado uma vez.\n\n"
        f"{settings.public_url}/#redefinir={token}\n\n"
        "Se você não fez este pedido, ignore esta mensagem. Sua senha atual continua válida.",
        action_url=f"{settings.public_url}/#redefinir={token}",
        action_label="Redefinir senha",
    )
