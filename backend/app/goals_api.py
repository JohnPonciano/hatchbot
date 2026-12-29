"""Rotas de metas e avisos. Tudo é da pessoa, ou do espaço aberto."""

from collections.abc import Callable
from datetime import date
from typing import Annotated, Any

from uuid import UUID
from fastapi import APIRouter, HTTPException, Path, Response
from pydantic import Field

from . import goals, notices
from .api import DB, BotId, CurrentUser, Payload

router = APIRouter(prefix="/api")
MessageId = Annotated[int, Path(gt=0, lt=2**63)]
Day = Annotated[date, Field(strict=False)]


class GoalBody(Payload):
    title: goals.Title
    target: goals.Amount
    due: Day
    starts: Day | None = None
    unit: Annotated[str, Field(max_length=20)] = ""
    start_value: goals.Amount = 0
    current: goals.Amount | None = None
    source: Annotated[str, Field(max_length=300)] = ""
    next_step: Annotated[str, Field(max_length=300)] = ""
    bot_id: BotId | None = None
    # O cartão do chat que a pessoa aceitou, com ou sem ajuste.
    message_id: Annotated[int, Field(gt=0, lt=2**63)] | None = None

    def goal(self) -> goals.GoalInput:
        try:
            return goals.GoalInput(**self.model_dump(exclude={"bot_id", "message_id"}))
        except ValueError as exc:
            detail = "O prazo precisa ser depois do começo." if "prazo" in str(exc) else (
                "O alvo precisa ser diferente do ponto de partida.")
            raise HTTPException(422, detail) from exc


class NumberBody(Payload):
    current: goals.Amount


def call(action: Callable[[], Any]) -> Any:
    try:
        return action()
    except goals.GoalError as exc:
        raise HTTPException(exc.status, exc.detail) from exc


@router.get("/goals")
def list_goals(conn: DB, user: CurrentUser) -> list[dict]:
    with conn.transaction():
        return goals.listing(conn, user.company_id, user.id)


@router.post("/goals", status_code=201)
def create_goal(payload: GoalBody, conn: DB, user: CurrentUser) -> dict:
    data = payload.goal()
    with conn.transaction():
        goal_id = call(lambda: goals.create(conn, user.company_id, user.id, data, payload.bot_id, "você")
                       if payload.message_id is None
                       else goals.answer(conn, user.company_id, user.id, payload.message_id, data, payload.bot_id))
        return goals.one(conn, user.company_id, user.id, goal_id)


@router.post("/goals/proposals/{message_id}/cancel", status_code=204)
def cancel_proposal(message_id: MessageId, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        call(lambda: goals.answer(conn, user.company_id, user.id, message_id, None))
    return Response(status_code=204)


@router.put("/goals/{goal_id}")
def edit_goal(goal_id: UUID, payload: GoalBody, conn: DB, user: CurrentUser) -> dict:
    data = payload.goal()
    with conn.transaction():
        call(lambda: goals.edit(conn, user.company_id, user.id, goal_id, data, payload.bot_id))
        return goals.one(conn, user.company_id, user.id, goal_id)


@router.post("/goals/{goal_id}/number")
def goal_number(goal_id: UUID, payload: NumberBody, conn: DB, user: CurrentUser) -> dict:
    with conn.transaction():
        call(lambda: goals.record(conn, user.company_id, user.id, goal_id, "você", payload.current))
        return goals.one(conn, user.company_id, user.id, goal_id)


@router.delete("/goals/{goal_id}", status_code=204)
def delete_goal(goal_id: UUID, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        call(lambda: goals.remove(conn, user.company_id, user.id, goal_id))
    return Response(status_code=204)


@router.get("/notices/prefs")
def notice_prefs(conn: DB, user: CurrentUser) -> dict:
    with conn.transaction():
        return notices.prefs(conn, user.company_id, user.id)


@router.put("/notices/prefs")
def save_notice_prefs(payload: notices.Prefs, conn: DB, user: CurrentUser) -> dict:
    if payload.end_hour <= payload.start_hour:
        raise HTTPException(422, "O fim do horário precisa ser depois do começo.")
    with conn.transaction():
        return notices.save(conn, user.company_id, user.id, payload)


@router.post("/notices/{message_id}/dismiss", status_code=204)
def dismiss_notice(message_id: MessageId, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        if not notices.dismiss(conn, user.company_id, user.id, message_id):
            raise HTTPException(404, "Aviso não encontrado.")
    return Response(status_code=204)
