"""Logins de sites guardados para um bot. A senha só sai daqui para o navegador dele, no site em que foi pedida.

Ela nunca vai para o chat, para a IA, para os passos do cartão nem para uma resposta da API.
"""

from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from .db import Connection
from .secret_store import decrypt_key, encrypt_key


def site_of(url: str) -> str | None:
    """O host exato, só em HTTPS: um login de loja.com não vale em loja.com.golpe.net nem em outro subdomínio."""
    try:
        parts = urlsplit(url)
        return parts.hostname if parts.scheme == "https" else None
    except ValueError:
        return None


def _scope(company_id: UUID, user_id: UUID, bot_id: UUID, site: str) -> str:
    return f"site-login:{company_id}:{user_id}:{bot_id}:{site}"


def save(conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID, site: str, username: str,
         password: str) -> None:
    conn.execute(
        """INSERT INTO site_logins (company_id, user_id, bot_id, site, username, encrypted_password)
           VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (bot_id, site) DO UPDATE SET
               company_id = EXCLUDED.company_id, user_id = EXCLUDED.user_id, username = EXCLUDED.username,
               encrypted_password = EXCLUDED.encrypted_password, updated_at = clock_timestamp()""",
        (company_id, user_id, bot_id, site, username,
         encrypt_key(_scope(company_id, user_id, bot_id, site), password)),
    )


def find(conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID, site: str) -> tuple[str, str] | None:
    """(usuário, senha) para digitar agora, ou None."""
    row = conn.execute(
        """SELECT username, encrypted_password FROM site_logins
           WHERE company_id = %s AND user_id = %s AND bot_id = %s AND site = %s""",
        (company_id, user_id, bot_id, site),
    ).fetchone()
    if row is None:
        return None
    return row["username"], decrypt_key(_scope(company_id, user_id, bot_id, site), row["encrypted_password"])


def listing(conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID) -> list[dict[str, Any]]:
    return conn.execute(
        """SELECT id, site, username FROM site_logins
           WHERE company_id = %s AND user_id = %s AND bot_id = %s ORDER BY site""",
        (company_id, user_id, bot_id),
    ).fetchall()
