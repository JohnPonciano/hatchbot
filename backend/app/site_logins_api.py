"""Rotas do cartão de login e da lista de logins guardados. A senha entra e nunca volta."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import Field, SecretStr, StringConstraints

from . import access, site_logins
from .api import DB, CurrentUser, Payload
from .enterprise import audit
from .integrations import IntegrationOwner
from .providers import ProviderError

router = APIRouter(prefix="/api/logins")


class LoginInput(Payload):
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=254)]
    password: SecretStr = Field(min_length=1, max_length=512)


@router.post("/approvals/{approval_id}")
def fill(approval_id: UUID, payload: LoginInput, conn: DB, user: CurrentUser) -> dict:
    """Guarda o login do site que o cartão pediu e continua a tarefa. O site vem do cartão, não da tela."""
    if user.impersonated_by:
        raise HTTPException(403, "Só a própria pessoa pode informar uma senha.")
    with conn.transaction():
        approval = conn.execute(
            """SELECT a.id, a.status, a.payload, a.conversation_id, a.action, a.message_id
               FROM approvals a JOIN conversations c ON c.id = a.conversation_id
               WHERE a.id = %s AND c.company_id = %s AND c.user_id = %s AND a.action = 'browse_permission'
                   AND a.message_id > c.cleared_through_message_id FOR UPDATE OF a""",
            (approval_id, user.company_id, user.id)).fetchone()
        if approval is None or not approval["payload"].get("form"):
            raise HTTPException(404, "Este pedido de login não existe mais.")
        if approval["status"] != "pending":
            return {"id": approval_id, "status": approval["status"]}
        data = approval["payload"]
        conn.execute("UPDATE approvals SET decided_by = %s WHERE id = %s", (user.person_id or user.id, approval_id))
        try:
            status = access.decide(conn, IntegrationOwner(user.company_id, user.id), approval, True, "once",
                                   user.allow_external_ai, saved_login=True)
            site_logins.save(conn, user.company_id, user.id, UUID(data["bot_id"]), data["site"],
                             payload.username, payload.password.get_secret_value())
        except access.AccessError as exc:
            raise HTTPException(409, str(exc)) from exc
        except ProviderError as exc:
            raise HTTPException(503, str(exc)) from exc
        audit(conn, user.company_id, user.person_id or user.id, "bot.login_saved", f"{data['bot_name']} · {data['site']}")
    return {"id": approval_id, "status": status}


@router.get("/bots/{bot_id}")
def saved(bot_id: UUID, conn: DB, user: CurrentUser) -> list[dict]:
    with conn.transaction():
        return site_logins.listing(conn, user.company_id, user.id, bot_id)


@router.delete("/{login_id}", status_code=204)
def forget(login_id: UUID, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        row = conn.execute("DELETE FROM site_logins WHERE id = %s AND company_id = %s AND user_id = %s RETURNING site",
                           (login_id, user.company_id, user.id)).fetchone()
        if row is None:
            raise HTTPException(404, "Login não encontrado.")
        audit(conn, user.company_id, user.person_id or user.id, "bot.login_deleted", row["site"])
    return Response(status_code=204)
