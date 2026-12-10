"""Perfil da pessoa (nome e senha) e senha temporária gerada pelo administrador."""

import secrets
from typing import Annotated
from uuid import UUID

from pydantic import StringConstraints

from .auth import hash_password, verify_password
from .db import Connection
from .enterprise import EnterpriseInput, WorkspaceError, audit, lock_workspace_admin

# Senha temporária: legível para ditar ou colar, sem letras que se confundem (0/O, 1/l/I).
TEMP_ALPHABET = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
TEMP_HOURS = 72
MIN_PASSWORD = 12

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Password = Annotated[str, StringConstraints(min_length=1, max_length=256)]


class ProfileInput(EnterpriseInput):
    name: Name


class PasswordInput(EnterpriseInput):
    current_password: Password
    new_password: Password


def temporary_password() -> str:
    groups = ("".join(secrets.choice(TEMP_ALPHABET) for _ in range(4)) for _ in range(3))
    return "-".join(groups)


def change_name(conn: Connection, user_id: UUID, name: str) -> None:
    conn.execute("UPDATE users SET name = %s WHERE id = %s", (name, user_id))


def change_password(
    conn: Connection, user_id: UUID, current: str, new: str, keep_session: str
) -> None:
    """Troca a senha conferindo a atual e encerra as outras sessões da pessoa."""
    row = conn.execute(
        "SELECT password_hash FROM users WHERE id = %s FOR UPDATE", (user_id,)
    ).fetchone()
    if row is None or not verify_password(current, row["password_hash"]):
        raise WorkspaceError(403, "A senha atual não confere.")
    if len(new) < MIN_PASSWORD:
        raise WorkspaceError(422, f"A nova senha precisa de pelo menos {MIN_PASSWORD} caracteres.")
    if new == current:
        raise WorkspaceError(422, "Escolha uma senha diferente da atual.")
    conn.execute(
        """UPDATE users SET password_hash = %s, must_change_password = false,
               password_expires_at = NULL WHERE id = %s""",
        (hash_password(new), user_id),
    )
    conn.execute(
        "DELETE FROM sessions WHERE user_id = %s AND token_hash <> %s", (user_id, keep_session)
    )


def reset_password(conn: Connection, company_id: UUID, actor_id: UUID, user_id: UUID) -> str:
    """O administrador gera uma senha temporária. Ela aparece só agora e derruba as sessões."""
    with conn.transaction():
        lock_workspace_admin(conn, company_id, actor_id)
        if actor_id == user_id:
            raise WorkspaceError(409, "Para trocar a sua própria senha, use o seu perfil.")
        target = conn.execute(
            """SELECT email, disabled_at, platform_admin FROM users
               WHERE id = %s AND company_id = %s FOR UPDATE""",
            (user_id, company_id),
        ).fetchone()
        if target is None:
            raise WorkspaceError(404, "Membro não encontrado.")
        # Um super admin administra todas as empresas: o admin de um workspace não pode
        # assumir essa conta trocando a senha dela (como em platform_tools.impersonate).
        if target["platform_admin"]:
            raise WorkspaceError(
                403, "A senha de um administrador da plataforma só é trocada por ele mesmo."
            )
        if target["disabled_at"] is not None:
            raise WorkspaceError(409, "Reative o acesso antes de gerar uma senha.")
        password = temporary_password()
        conn.execute(
            """UPDATE users SET password_hash = %s, must_change_password = true,
                   password_expires_at = clock_timestamp() + %s * interval '1 hour'
               WHERE id = %s""",
            (hash_password(password), TEMP_HOURS, user_id),
        )
        conn.execute("DELETE FROM sessions WHERE user_id = %s", (user_id,))
        audit(conn, company_id, actor_id, "member_temporary_password", target["email"])
    return password
