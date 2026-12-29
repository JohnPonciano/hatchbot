"""Rotas de clientes e acompanhamentos. Tudo é da pessoa, ou do espaço aberto."""

from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Path, Response
from pydantic import Field

from . import customer_tools, customers, followups
from .api import DB, BotId, CurrentUser, Payload, User
from .enterprise import audit
from .usage import TIMEZONE

router = APIRouter(prefix="/api")
MessageId = Annotated[int, Path(gt=0, lt=2**63)]
AnyId = Annotated[UUID, Field(strict=False)]


class FollowupBody(Payload):
    customer: Annotated[str, Field(min_length=2, max_length=120)]
    kind: Literal["payment", "back", "review"]
    texts: Annotated[list[Annotated[str, Field(max_length=600)]], Field(min_length=1, max_length=3)]
    bot_id: BotId
    starts: Annotated[date, Field(strict=False)] | None = None
    # O cartão do chat que a pessoa aceitou, com ou sem ajuste.
    message_id: Annotated[int, Field(gt=0, lt=2**63)] | None = None


class StopBody(Payload):
    reason: Literal["paid", "optout", "manual"]


class ForgetBody(Payload):
    # Itens da memória geral que citam o cliente e que a pessoa marcou para sair junto.
    memories: Annotated[list[AnyId], Field(max_length=200)] = []


class SettingsBody(Payload):
    keep_days: Literal[30, 90, 180, 365]
    daily: Annotated[int, Field(ge=0, le=followups.MAX_DAILY)]


def call(action: Callable[[], Any]) -> Any:
    try:
        return action()
    except customers.CustomerError as exc:
        raise HTTPException(exc.status, exc.detail) from exc


def manages(user: User) -> bool:
    return user.role == "admin" and user.space is None


@router.get("/customers")
def list_customers(conn: DB, user: CurrentUser) -> dict:
    with conn.transaction():
        used, daily = followups.usage_today(conn, user.company_id, datetime.now(ZoneInfo(TIMEZONE)))
        row = conn.execute(
            """SELECT customer_memory_days AS keep_days, (SELECT count(*) FROM customers WHERE company_id = c.id) AS everyone
               FROM companies c WHERE id = %s""", (user.company_id,)).fetchone()
        assert row is not None
        return {"items": customers.listing(conn, user.company_id, user.id), "keep_days": row["keep_days"], "daily": daily,
                "used": used, "everyone": row["everyone"] if manages(user) else None}


@router.post("/followups", status_code=204)
def create_followup(payload: FollowupBody, conn: DB, user: CurrentUser) -> Response:
    def make() -> UUID:
        return followups.create(conn, user.company_id, user.id, payload.bot_id, payload.customer, payload.kind, payload.texts,
                                customer_tools.starts_at(payload.starts))

    with conn.transaction():
        call(make if payload.message_id is None else lambda: customer_tools.answer(
            conn, user.company_id, user.id, payload.message_id or 0, make))
    return Response(status_code=204)


@router.post("/followups/proposals/{message_id}/cancel", status_code=204)
def cancel_proposal(message_id: MessageId, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        call(lambda: customer_tools.answer(conn, user.company_id, user.id, message_id, None))
    return Response(status_code=204)


@router.post("/followups/{followup_id}/stop", status_code=204)
def stop_followup(followup_id: UUID, payload: StopBody, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        call(lambda: followups.stop(conn, user.company_id, user.id, followup_id, payload.reason))
    return Response(status_code=204)


@router.put("/customers/settings", status_code=204)
def save_settings(payload: SettingsBody, conn: DB, user: CurrentUser) -> Response:
    if not manages(user):
        raise HTTPException(403, "Só quem administra a empresa muda isso, fora de um espaço.")
    with conn.transaction():
        conn.execute("UPDATE companies SET customer_memory_days = %s WHERE id = %s", (payload.keep_days, user.company_id))
        conn.execute(
            """INSERT INTO tool_limits (company_id, tool, daily) VALUES (%s, %s, %s)
               ON CONFLICT (company_id, tool) DO UPDATE SET daily = EXCLUDED.daily""",
            (user.company_id, followups.TOOL, payload.daily))
        audit(conn, user.company_id, user.person_id or user.id, "customers.settings_updated",
              f"{payload.keep_days} dias · {payload.daily} por dia")
    return Response(status_code=204)


@router.post("/customers/{customer_id}/allow", status_code=204)
def allow_customer(customer_id: UUID, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        row = call(lambda: customers.one(conn, user.company_id, user.id, customer_id))
        customers.set_optout(conn, user.company_id, user.id, row["name"], False)
    return Response(status_code=204)


@router.delete("/customers/notes/{note_id}", status_code=204)
def delete_note(note_id: UUID, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        gone = conn.execute(
            """DELETE FROM customer_notes n USING customers c WHERE n.id = %s AND c.id = n.customer_id
                   AND c.company_id = %s AND c.user_id = %s RETURNING n.id""", (note_id, user.company_id, user.id)).fetchone()
    if gone is None:
        raise HTTPException(404, "Anotação não encontrada.")
    return Response(status_code=204)


@router.post("/customers/{customer_id}/forget", status_code=204)
def forget_customer(customer_id: UUID, payload: ForgetBody, conn: DB, user: CurrentUser) -> Response:
    with conn.transaction():
        call(lambda: customers.forget(conn, user.company_id, user.id, customer_id, payload.memories))
        # Sem o nome: o registro não pode guardar o que a pessoa mandou apagar.
        audit(conn, user.company_id, user.person_id or user.id, "customers.forgotten", "1 cliente")
    return Response(status_code=204)


@router.delete("/customers", status_code=204)
def forget_everyone(conn: DB, user: CurrentUser, everyone: bool = False) -> Response:
    """everyone: a empresa inteira, com os espaços. Sem isso, só os clientes de quem pede."""
    if everyone and not manages(user):
        raise HTTPException(403, "Só quem administra a empresa apaga a memória de todos, fora de um espaço.")
    with conn.transaction():
        count = customers.forget_all(conn, user.company_id, None if everyone else user.id)
        audit(conn, user.company_id, user.person_id or user.id, "customers.forgotten",
              f"{count} clientes" + (" · empresa inteira" if everyone else ""))
    return Response(status_code=204)
