"""Rotas do cartão de primeiros passos, na conversa do bot."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import StringConstraints

from . import first_steps
from .api import DB, CurrentUser, Payload, User, conversation_for
from .db import Connection
from .integrations import IntegrationOwner

router = APIRouter(prefix="/api/bots/{bot_id}/first-steps")


class Service(Payload):
    service: Annotated[str, StringConstraints(max_length=60)]


def bot_of(conn: Connection, user: User, bot_id: UUID) -> dict:
    row = conn.execute(
        "SELECT id, name, focus, default_plugins FROM bots WHERE id = %s AND company_id = %s AND user_id = %s",
        (bot_id, user.company_id, user.id)).fetchone()
    if row is None:
        raise HTTPException(404, "Bot não encontrado.")
    return row


@router.get("")
def steps(bot_id: UUID, conn: DB, user: CurrentUser) -> list[dict]:
    with conn.transaction():
        return first_steps.status(conn, IntegrationOwner(user.company_id, user.id), bot_of(conn, user, bot_id))


@router.post("")
def connect(bot_id: UUID, payload: Service, conn: DB, user: CurrentUser) -> dict:
    """Abre o pedido de acesso. A tela decide o cartão em seguida, e o login volta para esta conversa."""
    with conn.transaction():
        approval = first_steps.request(
            conn, IntegrationOwner(user.company_id, user.id), bot_of(conn, user, bot_id),
            conversation_for(conn, user, bot_id), payload.service)
    if approval is None:
        raise HTTPException(409, "Este serviço já está ligado ou não está disponível.")
    return {"approval_id": approval}
