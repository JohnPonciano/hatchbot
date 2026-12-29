"""Espaços de trabalho: criar, escolher pessoas, abrir e levar bots para dentro ou para fora."""

import json
import secrets
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, HTTPException, Response
from pydantic import Field, StringConstraints

from . import company, spaces
from .api import DB, Bot, BotId, CurrentUser, Payload, SessionToken, User, insert_bot
from .auth import hash_password, token_hash
from .db import Connection
from .enterprise import audit
from .templates import BotInput

router = APIRouter(prefix="/api/spaces")


class SpaceInput(Payload):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    members: Annotated[list[BotId], Field(max_length=200)] = Field(default_factory=list)


def own_account(user: User) -> None:
    if user.company_access or user.impersonated_by:
        raise HTTPException(403, "No modo suporte não dá para usar os espaços da empresa.")


def find(conn: Connection, user: User, space_id: UUID) -> dict:
    """Espaço que a pessoa enxerga: participa dele ou administra a empresa."""
    own_account(user)
    row = conn.execute(
        """SELECT t.id, t.owner_id, t.name, t.created_by,
                  EXISTS (SELECT 1 FROM team_space_members m
                          WHERE m.space_id = t.id AND m.user_id = %s) AS member
           FROM team_spaces t WHERE t.id = %s AND t.company_id = %s""",
        (user.id, space_id, user.company_id),
    ).fetchone()
    if row is None or not (row["member"] or user.role == "admin"):
        raise HTTPException(404, "Espaço não encontrado.")
    return {**row, "can_manage": user.role == "admin" or row["created_by"] == user.id}


def managed(conn: Connection, user: User, space_id: UUID) -> dict:
    space = find(conn, user, space_id)
    if not space["can_manage"]:
        raise HTTPException(403, "Só quem administra este espaço pode fazer isso.")
    return space


def set_members(conn: Connection, user: User, space_id: UUID, members: list[UUID]) -> None:
    chosen = list(set(members))
    known = conn.execute(
        """SELECT count(*) AS n FROM users WHERE id = ANY(%s) AND company_id = %s
           AND disabled_at IS NULL AND NOT is_space""",
        (chosen, user.company_id),
    ).fetchone()
    if known is None or known["n"] != len(chosen):
        raise HTTPException(422, "Escolha só pessoas ativas da sua empresa.")
    conn.execute("DELETE FROM team_space_members WHERE space_id = %s AND NOT user_id = ANY(%s)", (space_id, chosen))
    conn.execute(
        """INSERT INTO team_space_members (space_id, user_id) SELECT %s, unnest(%s::uuid[])
           ON CONFLICT DO NOTHING""",
        (space_id, chosen),
    )


@router.get("")
def list_spaces(conn: DB, user: CurrentUser) -> dict:
    if user.company_access or user.impersonated_by:
        return {"spaces": [], "people": []}
    with conn.transaction():
        rows = conn.execute(
            """SELECT t.id, t.name, t.created_by,
                      (SELECT count(*) FROM bots b WHERE b.user_id = t.owner_id) AS bots,
                      ARRAY(SELECT m.user_id FROM team_space_members m WHERE m.space_id = t.id) AS members
               FROM team_spaces t WHERE t.company_id = %s ORDER BY lower(t.name)""",
            (user.company_id,),
        ).fetchall()
        people = conn.execute(
            """SELECT id, name, email FROM users WHERE company_id = %s AND disabled_at IS NULL AND NOT is_space
               ORDER BY lower(name), id""",
            (user.company_id,),
        ).fetchall()
    admin = user.role == "admin"
    return {
        "spaces": [
            {"id": row["id"], "name": row["name"], "bots": row["bots"], "members": row["members"],
             "member": user.id in row["members"], "can_manage": admin or row["created_by"] == user.id}
            for row in rows if admin or user.id in row["members"]
        ],
        "people": people,
    }


def make_space(conn: Connection, user: User, payload: SpaceInput) -> dict:
    """Roda na transação de quem chama. Nome repetido levanta UniqueViolation."""
    owner = conn.execute(
        """INSERT INTO users (id, company_id, email, name, password_hash, role, briefing_enabled, is_space)
           SELECT id, %s, 'espaco-' || id || '@espaco.invalid', %s, %s, 'member', false, true
           FROM (SELECT gen_random_uuid() AS id) novo RETURNING id""",
        (user.company_id, payload.name, hash_password(secrets.token_urlsafe(32))),
    ).fetchone()
    assert owner is not None
    space = conn.execute(
        """INSERT INTO team_spaces (company_id, owner_id, name, created_by)
           VALUES (%s, %s, %s, %s) RETURNING id, owner_id""",
        (user.company_id, owner["id"], payload.name, user.id),
    ).fetchone()
    assert space is not None
    set_members(conn, user, space["id"], [*payload.members, user.id])
    audit(conn, user.company_id, user.id, "space.created", payload.name)
    return space


@router.post("", status_code=201)
def create_space(payload: SpaceInput, conn: DB, user: CurrentUser) -> dict:
    own_account(user)
    try:
        with conn.transaction():
            space = make_space(conn, user, payload)
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(409, "Já existe um espaço com esse nome.") from exc
    return {"id": space["id"]}


def activate(conn: Connection, user: User, session: str, space_id: UUID | None) -> None:
    conn.execute(
        "UPDATE sessions SET active_space_id = %s WHERE token_hash = %s AND user_id = %s",
        (space_id, token_hash(session), user.id),
    )


class OpenInput(Payload):
    space_id: BotId | None


@router.post("/open", status_code=204)
def open_space(payload: OpenInput, conn: DB, user: CurrentUser, dot_session: SessionToken = None) -> Response:
    """Troca o contexto desta sessão. Nulo volta para os bots da própria pessoa."""
    own_account(user)
    assert dot_session
    with conn.transaction():
        if payload.space_id is not None and not find(conn, user, payload.space_id)["member"]:
            raise HTTPException(403, "Entre como membro deste espaço para abrir.")
        activate(conn, user, dot_session, payload.space_id)
    return Response(status_code=204)


class CardInput(Payload):
    space_id: BotId
    # Nulo: a ficha principal.
    card_id: BotId | None


@router.post("/card", status_code=204)
def choose_card(payload: CardInput, conn: DB, user: CurrentUser) -> Response:
    """Qual empresa o espaço atende. Até alguém escolher, os bots dele não falam por nenhuma."""
    with conn.transaction():
        space = managed(conn, user, payload.space_id)
        card = company.load_card(conn, user.company_id, payload.card_id)
        if card is None:
            raise HTTPException(404, "Ficha não encontrada.")
        conn.execute("UPDATE team_spaces SET card_id = %s, card_chosen = true WHERE id = %s AND company_id = %s",
                     (payload.card_id, space["id"], user.company_id))
        audit(conn, user.company_id, user.id, "space.card", f"{space['name']} → {card.name}")
    return Response(status_code=204)


class TransferInput(Payload):
    bot_id: BotId
    # Nulo: para os bots da própria pessoa.
    space_id: BotId | None
    mode: Literal["copy", "move"]


@router.post("/transfer")
def transfer_bot(payload: TransferInput, conn: DB, user: CurrentUser) -> dict:
    """Copiar cria um bot igual, sem conversa nem logins. Mover leva tudo e tira do lugar antigo."""
    own_account(user)
    with conn.transaction():
        bot = conn.execute(
            """SELECT b.*, t.id AS space_id FROM bots b LEFT JOIN team_spaces t ON t.owner_id = b.user_id
               WHERE b.id = %s AND b.company_id = %s FOR UPDATE OF b""",
            (payload.bot_id, user.company_id),
        ).fetchone()
        if bot is None or (bot["space_id"] is None and bot["user_id"] != user.id):
            raise HTTPException(404, "Bot não encontrado.")
        source = find(conn, user, bot["space_id"]) if bot["space_id"] else None
        if source and not source["member"]:
            raise HTTPException(404, "Bot não encontrado.")
        if source and payload.mode == "move" and not source["can_manage"]:
            raise HTTPException(403, "Só quem administra este espaço pode tirar um bot dele. Você pode copiar.")
        target = find(conn, user, payload.space_id) if payload.space_id else None
        if target and not target["member"]:
            raise HTTPException(403, "Entre como membro deste espaço antes.")
        owner_id = target["owner_id"] if target else user.id
        if payload.mode == "move":
            if owner_id == bot["user_id"]:
                raise HTTPException(409, "O bot já está nesse lugar.")
            spaces.move_bot(conn, bot, owner_id)
            conn.execute("SELECT pg_notify('dot_events', %s)", (json.dumps(
                {"type": "bot_deleted", "user_id": str(bot["user_id"]), "bot_id": str(bot["id"])}),))
            moved = bot["id"]
        else:
            moved = copy_bot(conn, user, bot, owner_id).id
        where = target["name"] if target else "bots de " + user.name
        audit(conn, user.company_id, user.id, f"space.bot_{payload.mode}", f"{bot['name']} → {where}")
    return {"id": moved}


def copy_bot(conn: Connection, user: User, bot: dict, owner_id: UUID) -> Bot:
    from dataclasses import replace

    fields = {key: bot[key] for key in BotInput.model_fields if key in bot}
    fields["name"] = spaces.free_name(conn, user.company_id, owner_id, bot["name"])
    # model_construct: o original já foi validado, e o texto dele pode ter crescido com as skills.
    return insert_bot(BotInput.model_construct(**fields), conn, replace(user, id=owner_id))


@router.post("/{space_id}", status_code=204)
def update_space(space_id: UUID, payload: SpaceInput, conn: DB, user: CurrentUser) -> Response:
    try:
        with conn.transaction():
            space = managed(conn, user, space_id)
            conn.execute("UPDATE team_spaces SET name = %s WHERE id = %s", (payload.name, space_id))
            conn.execute("UPDATE users SET name = %s WHERE id = %s", (payload.name, space["owner_id"]))
            set_members(conn, user, space_id, payload.members)
            audit(conn, user.company_id, user.id, "space.updated", payload.name)
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(409, "Já existe um espaço com esse nome.") from exc
    return Response(status_code=204)


@router.post("/{space_id}/delete", status_code=204)
def delete_space(space_id: UUID, conn: DB, user: CurrentUser) -> Response:
    """Só vazio: apagar um espaço nunca apaga bots por tabela."""
    with conn.transaction():
        space = managed(conn, user, space_id)
        if conn.execute("SELECT 1 FROM bots WHERE user_id = %s LIMIT 1", (space["owner_id"],)).fetchone():
            raise HTTPException(409, "Tire os bots deste espaço antes de apagar: mova ou exclua cada um.")
        conn.execute("DELETE FROM team_spaces WHERE id = %s", (space_id,))
        # O extrato de uso aponta para o dono do espaço, então a linha fica, desativada.
        conn.execute("UPDATE users SET disabled_at = clock_timestamp() WHERE id = %s", (space["owner_id"],))
        audit(conn, user.company_id, user.id, "space.deleted", space["name"])
    return Response(status_code=204)
