"""Sessão de login: quanto dura, os cookies dela e a renovação a cada abertura do app."""

import os

from fastapi import Response

from .db import Connection

SESSION_COOKIE = "dot_session"
# Sessão do super admin guardada enquanto ele usa "entrar como"; volta a valer ao sair.
ADMIN_SESSION_COOKIE = "dot_admin_session"
# Contados da última abertura do app, não do login: quem usa não volta a digitar a senha.
SESSION_SECONDS = 30 * 24 * 60 * 60


def set_cookie(response: Response, token: str, *, seconds: int = SESSION_SECONDS,
               name: str = SESSION_COOKIE) -> None:
    response.set_cookie(name, token, max_age=seconds, httponly=True, samesite="strict",
                        secure=os.getenv("COOKIE_SECURE") == "1")


def renew(conn: Connection, token_hash: str) -> bool:
    """Empurra o fim da sessão. Acesso de super admin (1 h) tem prazo fixo e não renova."""
    with conn.transaction():
        return conn.execute(
            """UPDATE sessions SET expires_at = clock_timestamp() + %s * interval '1 second'
               WHERE token_hash = %s AND impersonator_id IS NULL
                 AND expires_at > clock_timestamp() RETURNING 1""",
            (SESSION_SECONDS, token_hash),
        ).fetchone() is not None
