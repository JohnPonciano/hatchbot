"""Rotas do cartão de login e da lista de logins guardados. A senha entra e nunca volta."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import Field, SecretStr, StringConstraints

from . import access, browser, site_logins
from .api import DB, CurrentUser, Payload, User, conversation_for, owned_bot
from .db import Connection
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
        if approval is None or not approval["payload"].get("form") or approval["payload"].get("manual"):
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


class PageInput(Payload):
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]


@router.post("/bots/{bot_id}/card", status_code=201)
def ask(bot_id: UUID, payload: PageInput, conn: DB, user: CurrentUser) -> dict:
    """A página aberta pede login: o cartão vai para a conversa do bot, onde o teclado do celular funciona."""
    if user.impersonated_by:
        raise HTTPException(403, "Só a própria pessoa pode informar uma senha.")
    site = site_logins.site_of(payload.url)
    if site is None:
        raise HTTPException(422, "Este site não usa conexão segura.")
    with conn.transaction():
        owned_bot(conn, user, bot_id)
        bot = conn.execute("SELECT name FROM bots WHERE id = %s AND company_id = %s AND user_id = %s FOR UPDATE",
                           (bot_id, user.company_id, user.id)).fetchone()
        assert bot is not None
        conversation_id = conversation_for(conn, user, bot_id)
        # Um cartão por site: o antigo, que ficou para cima na conversa, sai de cena.
        for old in conn.execute(
            """SELECT id, message_id FROM approvals WHERE conversation_id = %s AND status = 'pending'
               AND action = 'browse_permission' AND payload->>'manual' = 'true' AND payload->>'site' = %s FOR UPDATE""",
            (conversation_id, site)).fetchall():
            access.close_card(conn, old, False, replaced=True)
        saved = conn.execute(
            "SELECT username FROM site_logins WHERE company_id = %s AND user_id = %s AND bot_id = %s AND site = %s",
            (user.company_id, user.id, bot_id, site)).fetchone()
        card = access.ask(conn, conversation_id, "browse_permission", f"Entre na sua conta em {site}.", {
            "bot_id": str(bot_id), "bot_name": bot["name"], "goal": f"Conectar {site}", "need": "login", "site": site,
            "step": None, "draft": None, "form": True, "manual": True, "saved": saved["username"] if saved else None,
        # Sem a consulta: ela pode levar um código da sessão, e a página ainda está aberta no navegador.
        }, {"url": payload.url.split("?")[0].split("#")[0]})
    return {"id": card, "site": site}


class CardInput(Payload):
    username: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254)] = ""
    # Sem senha nem código, entra com o login que já está no cofre.
    password: SecretStr | None = Field(default=None, min_length=1, max_length=512)
    code: SecretStr | None = Field(default=None, min_length=1, max_length=20)


def open_card(conn: Connection, user: User, approval_id: UUID) -> dict:
    card = conn.execute(
        """SELECT a.id, a.status, a.payload, a.conversation_id, a.message_id
           FROM approvals a JOIN conversations c ON c.id = a.conversation_id
           WHERE a.id = %s AND c.company_id = %s AND c.user_id = %s AND a.payload->>'manual' = 'true'
               AND a.status = 'pending' AND a.message_id > c.cleared_through_message_id FOR UPDATE OF a""",
        (approval_id, user.company_id, user.id)).fetchone()
    if card is None:
        raise HTTPException(404, "Este pedido de login não existe mais.")
    return card


@router.post("/cards/{approval_id}")
def enter(approval_id: UUID, payload: CardInput, conn: DB, user: CurrentUser) -> dict:
    """Entra no site com o que a pessoa preencheu no cartão. O site e a página vêm do cartão, não da tela."""
    if user.impersonated_by:
        raise HTTPException(403, "Só a própria pessoa pode informar uma senha.")
    typed = payload.password.get_secret_value() if payload.password else None
    if typed and not payload.username:
        raise HTTPException(422, "Informe o e-mail ou usuário.")
    try:
        with conn.transaction():
            data = open_card(conn, user, approval_id)["payload"]
            bot_id, site = UUID(data["bot_id"]), data["site"]
            owned_bot(conn, user, bot_id)
            if payload.code:
                step = {"site": data.get("code") or "", "code": payload.code.get_secret_value().strip()}
            else:
                login = (payload.username, typed) if typed else site_logins.find(
                    conn, user.company_id, user.id, bot_id, site)
                if login is None:
                    raise HTTPException(404, "Não há login guardado para este site.")
                step = {"site": site, "url": data["resume"]["url"], "username": login[0], "password": login[1]}
        result = site_logins.enter(bot_id, step)
        if result.get("error"):
            raise HTTPException(409, str(result["error"]))
        refused, code = result.get("refused") is True, result.get("code")
        with conn.transaction():
            card = open_card(conn, user, approval_id)
            # Recusado pelo site: não troca um login bom do cofre por um erro de digitação.
            if typed and not refused:
                owned_bot(conn, user, bot_id)
                site_logins.save(conn, user.company_id, user.id, bot_id, site, payload.username, typed)
                audit(conn, user.company_id, user.person_id or user.id, "bot.login_saved", f"{data['bot_name']} · {site}")
            if refused or code or result.get("expired") or result.get("held"):
                access.change_card(conn, card, retry=refused, code=code, expired=bool(result.get("expired")),
                                   held=bool(result.get("held")),
                                   **({"saved": payload.username} if typed and not refused else {}))
                return {"status": "pending"}
            conn.execute("UPDATE approvals SET decided_by = %s WHERE id = %s", (user.person_id or user.id, approval_id))
            access.close_card(conn, card, True)
    except (browser.BrowserUnavailable, ProviderError) as exc:
        raise HTTPException(503, str(exc)) from exc
    return {"status": "approved"}


@router.get("")
def vault(conn: DB, user: CurrentUser) -> list[dict]:
    with conn.transaction():
        return site_logins.vault(conn, user.company_id, user.id)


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
