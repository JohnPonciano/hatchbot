"""Logins de sites guardados para um bot. A senha só sai daqui para o navegador dele, no site em que foi pedida.

Ela nunca vai para o chat, para a IA, para os passos do cartão nem para uma resposta da API.
"""

from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from . import browser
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


def enter(bot_id: UUID, step: dict[str, str]) -> dict[str, Any]:
    """Leva o login ou o código para a página. Só no navegador da nuvem: a senha não vai para o computador da pessoa."""
    if browser.on_computer(bot_id):
        return {"error": "Este bot usa o navegador do seu computador. Entre na conta por lá."}
    base, headers = browser._resolve(bot_id)
    try:
        with httpx.Client(timeout=75, trust_env=False) as client:
            response = client.post(f"{base}/sessions/{bot_id}/login", headers=headers, json=step)
    except httpx.HTTPError:
        # Sem a causa: o pedido leva a senha, e ela não deve chegar a nenhum registro.
        raise browser.BrowserUnavailable("O navegador dos bots está indisponível.") from None
    if response.status_code != 200:
        raise browser.BrowserUnavailable("O navegador do bot não abriu. Tente de novo em instantes.")
    result = response.json()
    return result if isinstance(result, dict) else {}


def vault(conn: Connection, company_id: UUID, user_id: UUID) -> list[dict[str, Any]]:
    """Tudo o que a pessoa guardou, de todos os bots dela. A senha não sai nem cifrada."""
    return conn.execute(
        """SELECT l.id, l.site, l.username, l.updated_at, b.name AS bot FROM site_logins l
           JOIN bots b ON b.id = l.bot_id AND b.company_id = l.company_id AND b.user_id = l.user_id
           WHERE l.company_id = %s AND l.user_id = %s ORDER BY l.site, b.name""",
        (company_id, user_id),
    ).fetchall()


def listing(conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID) -> list[dict[str, Any]]:
    return conn.execute(
        """SELECT id, site, username FROM site_logins
           WHERE company_id = %s AND user_id = %s AND bot_id = %s ORDER BY site""",
        (company_id, user_id, bot_id),
    ).fetchall()
