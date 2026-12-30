"""Plano sob medida: a Plataforma combina nome, preço e limites com uma empresa.

Pode valer na hora ou virar proposta. A proposta aparece em Planos só para quem administra a empresa,
e nada muda até o pagamento ser confirmado.
"""

from typing import Annotated, Any, Literal, Self
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from psycopg.types.json import Jsonb
from pydantic import Field, StringConstraints, model_validator

from . import billing, platform
from .api import DB, Payload, PlatformAdmin
from .db import Connection

router = APIRouter(prefix="/api")


class Terms(Payload):
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    price_cents: Annotated[int, Field(ge=0, le=100_000_000)]
    monthly_credits: Annotated[int, Field(ge=0, le=10_000_000)]
    bots: Annotated[int, Field(ge=1, le=100_000)]
    # Vazio: sem limite de pessoas.
    users: Annotated[int, Field(ge=1, le=100_000)] | None
    machines: Annotated[int, Field(ge=1, le=1_000)]
    own_key: bool = False
    # O que mais foi combinado, como implantação ou prazo de atendimento. O cliente lê.
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""

    @model_validator(mode="after")
    def no_credits_with_own_key(self) -> Self:
        if self.own_key:
            self.monthly_credits = 0
        return self


class CustomPlan(Payload):
    mode: Literal["offer", "apply"]
    terms: Terms


def drop_order(conn: Connection, company_id: UUID) -> None:
    """O pedido aberto era da proposta antiga: pagar por ela liberaria o que não vale mais."""
    conn.execute(
        """UPDATE plan_orders SET cancelled_at = clock_timestamp()
           WHERE company_id = %s AND plan = 'custom' AND paid_at IS NULL AND cancelled_at IS NULL""", (company_id,))


def activate(conn: Connection, company_id: UUID, terms: dict[str, Any]) -> None:
    """Os números combinados já são o total: extras de antes não somam por cima."""
    conn.execute(
        """UPDATE companies SET plan = 'custom', custom_plan = %s, plan_offer = NULL, own_key = %s, monthly_credits = %s,
               extra_bots = 0, extra_seats = 0, extra_machines = 0 WHERE id = %s""",
        (Jsonb(terms), terms["own_key"], terms["monthly_credits"], company_id))


@router.put("/platform/companies/{company_id}/custom-plan", status_code=204)
def save(company_id: UUID, payload: CustomPlan, conn: DB, user: PlatformAdmin) -> Response:
    terms = payload.terms.model_dump()
    if payload.mode == "offer" and not terms["price_cents"]:
        raise HTTPException(422, "Diga o preço da proposta. Para liberar sem cobrança, aplique agora.")
    with conn.transaction():
        row = conn.execute("SELECT name FROM companies WHERE id = %s FOR UPDATE", (company_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Empresa não encontrada.")
        if payload.mode == "offer":
            drop_order(conn, company_id)
            conn.execute("UPDATE companies SET plan_offer = %s WHERE id = %s", (Jsonb(terms), company_id))
        else:
            billing.cancel_plan(conn, company_id)
            activate(conn, company_id, terms)
        price = f"{terms['price_cents'] / 100:.2f}".replace(".", ",")
        platform.audit(conn, user.id, company_id, "company.plan_offer" if payload.mode == "offer" else "company.plan_custom",
                       f"{row['name']}: {terms['label']}, R$ {price} por mês")
    return Response(status_code=204)


@router.delete("/platform/companies/{company_id}/custom-plan", status_code=204)
def withdraw(company_id: UUID, conn: DB, user: PlatformAdmin) -> Response:
    """Retira a proposta. O plano que a empresa usa hoje não muda."""
    with conn.transaction():
        name = platform.company_name(conn, company_id)
        if conn.execute("UPDATE companies SET plan_offer = NULL WHERE id = %s AND plan_offer IS NOT NULL",
                        (company_id,)).rowcount:
            drop_order(conn, company_id)
            platform.audit(conn, user.id, company_id, "company.plan_offer_removed", name)
    return Response(status_code=204)
