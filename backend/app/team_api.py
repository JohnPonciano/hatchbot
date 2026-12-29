"""Criar uma equipe dentro de um espaço, novo ou existente. Tudo nasce junto ou nada nasce."""

from dataclasses import replace
from typing import Annotated, Self
from uuid import UUID

import psycopg
from fastapi import APIRouter, HTTPException, Response
from pydantic import Field, StringConstraints, model_validator

from . import company, events, first_steps, spaces, team_plan
from .actions import post
from .api import BOT_COLUMNS, DB, Bot, BotId, CurrentUser, Payload, SessionToken, User, conversation_for, insert_bot
from .company_api import with_ai
from .db import Connection
from .enterprise import audit
from .spaces_api import SpaceInput, activate, find, make_space, own_account
from .templates import BotInput

# Dentro de /api/spaces: é a pessoa que cria, esteja ela em qual espaço estiver.
router = APIRouter(prefix="/api/spaces/team")
Goal = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1500)]


def joined(conn: Connection, user: User, space_id: UUID) -> dict:
    space = find(conn, user, space_id)
    if not space["member"]:
        raise HTTPException(403, "Entre como membro deste espaço antes.")
    return space


class PlanInput(Payload):
    goal: Goal
    # Vazio: a equipe vai para um espaço novo.
    space_id: BotId | None = None
    # A ficha do espaço novo. Vazio: a principal.
    card_id: BotId | None = None


def card_of(conn: Connection, user: User, card_id: UUID | None) -> company.CompanyProfile:
    card = company.load_card(conn, user.company_id, card_id)
    if card is None:
        raise HTTPException(404, "Ficha não encontrada.")
    return card


@router.post("/plan")
def plan_team(payload: PlanInput, conn: DB, user: CurrentUser) -> list[company.Suggestion]:
    """Sugere os bots para o trabalho descrito. Não cria nada."""
    own_account(user)
    with conn.transaction():
        profile = card_of(conn, user, payload.card_id)
        taken: set[str] = set()
        if payload.space_id:
            owner = joined(conn, user, payload.space_id)["owner_id"]
            profile = company.load_for(conn, user.company_id, owner)
            taken = {row["name"].casefold() for row in conn.execute(
                "SELECT name FROM bots WHERE company_id = %s AND user_id = %s", (user.company_id, owner)).fetchall()}
    return with_ai(conn, user, "equilibrado", None, "suggest",
                   lambda provider: team_plan.plan(provider, profile, payload.goal, taken))


class CreateInput(Payload):
    goal: Goal
    space_id: BotId | None = None
    space: SpaceInput | None = None
    card_id: BotId | None = None
    bots: Annotated[list[BotInput], Field(min_length=1, max_length=team_plan.TEAM_MAX)]
    # A mesma chave devolve a equipe já criada, em vez de criar outra.
    idempotency_key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=300)]

    @model_validator(mode="after")
    def one_place(self) -> Self:
        if (self.space_id is None) == (self.space is None):
            raise ValueError("Escolha um espaço existente ou dê nome a um novo.")
        if self.space_id and self.card_id:
            raise ValueError("Um espaço que já existe usa a própria ficha.")
        return self


class Created(Payload):
    space_id: UUID
    bots: list[Bot]


def existing(conn: Connection, install: tuple) -> Created:
    """O mesmo pedido de novo: devolve a equipe só se a pessoa ainda participa do espaço dela."""
    space = conn.execute(
        """SELECT t.id, t.owner_id, i.bots FROM team_installs i
           JOIN bots b ON b.company_id = i.company_id AND b.id = ANY(i.bots)
           JOIN team_spaces t ON t.company_id = i.company_id AND t.owner_id = b.user_id
           JOIN team_space_members m ON m.space_id = t.id AND m.user_id = i.user_id
           WHERE i.company_id = %s AND i.user_id = %s AND i.idempotency_key = %s LIMIT 1""", install).fetchone()
    if space is None:
        raise HTTPException(409, "Essa equipe já foi criada e não está mais em um espaço seu. Comece de novo.")
    rows = conn.execute(
        f"SELECT {BOT_COLUMNS} FROM bots WHERE company_id = %s AND user_id = %s AND id = ANY(%s) ORDER BY created_at, name",
        (install[0], space["owner_id"], space["bots"])).fetchall()
    return Created(space_id=space["id"], bots=[Bot(**row) for row in rows])


def welcome(conn: Connection, owner: User, bots: list[Bot], goal: str) -> None:
    """A conversa do primeiro bot já abre com o combinado e um caminho para começar."""
    lead, *others = bots
    agreed = "; ".join(line.strip() for line in goal.splitlines() if line.strip())[:300]
    team = f" Comigo na equipe: {', '.join(bot.name for bot in others)}." if others else ""
    post(conn, conversation_for(conn, owner, lead.id),
         f"Tudo pronto por aqui!{team} O combinado é: “{agreed}”. Por onde começamos?", lead.name,
         payload={"suggestions": ["O que você precisa de mim para começar?", "Monta um plano para esta semana",
                                  "O que você faz sem precisar de mim?"]})


@router.post("/create", status_code=201)
def create_team(
    payload: CreateInput, conn: DB, user: CurrentUser, response: Response, dot_session: SessionToken = None,
) -> Created:
    """Cria o espaço, se for novo, e os bots nele, e abre o espaço para a pessoa."""
    own_account(user)
    assert dot_session
    install = (user.company_id, user.id, payload.idempotency_key)
    try:
        with conn.transaction():
            # O segundo pedido igual espera aqui o primeiro terminar.
            if conn.execute(
                """INSERT INTO team_installs (company_id, user_id, idempotency_key) VALUES (%s, %s, %s)
                   ON CONFLICT DO NOTHING RETURNING 1""", install).fetchone() is None:
                response.status_code = 200
                return existing(conn, install)
            if payload.space:
                card_of(conn, user, payload.card_id)
                space = make_space(conn, user, payload.space)
                conn.execute("UPDATE team_spaces SET card_id = %s, card_chosen = true WHERE id = %s AND company_id = %s",
                             (payload.card_id, space["id"], user.company_id))
            else:
                assert payload.space_id
                space = joined(conn, user, payload.space_id)
            owner = replace(user, id=space["owner_id"], person_id=user.id)
            bots = []
            for item in payload.bots:
                name = spaces.free_name(conn, user.company_id, owner.id, item.name)
                bots.append(insert_bot(item.model_copy(update={"name": name}), conn, owner))
            conn.execute(
                "UPDATE team_installs SET bots = %s WHERE company_id = %s AND user_id = %s AND idempotency_key = %s",
                ([bot.id for bot in bots], *install))
            welcome(conn, owner, bots, payload.goal)
            for bot in bots:
                first_steps.greet(conn, bot)
            activate(conn, user, dot_session, space["id"])
            events.emit(conn, user.company_id, user.id, "team_hatched", bots=len(bots))
            audit(conn, user.company_id, user.id, "space.team_created", ", ".join(bot.name for bot in bots))
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(409, "Já existe um espaço com esse nome.") from exc
    return Created(space_id=space["id"], bots=bots)
