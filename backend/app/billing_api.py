"""Rotas de planos e pedidos: a empresa escolhe e desiste, a Plataforma confirma o pagamento."""

import json
import os
import secrets
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import StringConstraints

from . import billing, credits, pix, platform
from .api import DB, CurrentUser, Payload, PlatformAdmin, WorkspaceAdmin, audit, demo_mode

router = APIRouter(prefix="/api")
# https:// vira botão. Sem dois-pontos é Pix copia e cola. Nenhum outro endereço passa.
PaymentLink = Annotated[str, StringConstraints(
    strip_whitespace=True, max_length=1000, pattern=r"^(https://\S+|[^:\r\n]*)$")]


class PlanOrder(Payload):
    plan: Literal["personal", "starter", "equipe", "custom"]
    own_key: bool = False


class PackInput(Payload):
    sku: Annotated[str, StringConstraints(max_length=20)]


@router.get("/plans")
def plans(conn: DB, user: CurrentUser) -> dict:
    with conn.transaction():
        found = billing.view(conn, user.company_id)
    # O pedido e o link de pagamento são de quem administra a empresa.
    return found if user.role == "admin" else {**found, "order": None, "paid": None, "offer": None, "current": {**found["current"], "price_cents": None}}


@router.post("/plans/orders", status_code=201)
def order_plan(payload: PlanOrder, conn: DB, user: WorkspaceAdmin) -> dict:
    with conn.transaction():
        billing.request_plan(conn, user.company_id, user.id, payload.plan, payload.own_key)
        found = billing.view(conn, user.company_id)
        audit(conn, user.company_id, user.id, "plan.order", f"pedido do plano {found['order']['label']}")
        return found


@router.post("/plans/orders/cancel")
def cancel_plan(conn: DB, user: WorkspaceAdmin) -> dict:
    with conn.transaction():
        if billing.cancel_plan(conn, user.company_id):
            audit(conn, user.company_id, user.id, "plan.order_cancelled", "pedido de plano cancelado")
        return billing.view(conn, user.company_id)


@router.get("/public/plans")
def public_plans(conn: DB, response: Response) -> dict:
    """Preço, créditos e respostas de cada plano, para o site mostrar a mesma conta do app."""
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Cache-Control"] = "public, max-age=300"
    with conn.transaction():
        return billing.catalog()


@router.post("/credits/packs", status_code=201)
def buy_credit_pack(payload: PackInput, conn: DB, user: WorkspaceAdmin) -> dict:
    """Pacote pré-pago de excedente. Na demonstração já entra pago; em produção fica pendente
    até o pagamento ser confirmado."""
    if payload.sku not in credits.PACKS:
        raise HTTPException(422, "Pacote desconhecido.")
    with conn.transaction():
        pack = credits.buy_pack(conn, user.company_id, user.id, payload.sku, paid=demo_mode())
        audit(conn, user.company_id, user.id, "credits.pack", credits.PACKS[payload.sku].label)
    return {**pack, "pending": pack["paid_at"] is None}


@router.post("/credits/packs/{pack_id}/cancel", status_code=204)
def cancel_credit_pack(pack_id: UUID, conn: DB, user: WorkspaceAdmin) -> Response:
    with conn.transaction():
        if not billing.cancel_pack(conn, user.company_id, pack_id):
            raise HTTPException(409, "Este pedido já foi pago ou não existe mais.")
        audit(conn, user.company_id, user.id, "credits.pack_cancelled", "pedido de créditos cancelado")
    return Response(status_code=204)


def gateway(x_billing_token: str | None) -> None:
    expected = os.getenv("BILLING_WEBHOOK_TOKEN", "")
    if not expected or not x_billing_token or not secrets.compare_digest(
        x_billing_token.encode(), expected.encode()
    ):
        raise HTTPException(401, "Token de cobrança inválido.")


@router.post("/billing/packs/{pack_id}/paid", status_code=204)
def confirm_credit_pack(
    pack_id: UUID, conn: DB, x_billing_token: Annotated[str | None, Header()] = None
) -> Response:
    """Webhook do meio de pagamento (Pix, cartão): libera o pacote por 90 dias."""
    gateway(x_billing_token)
    with conn.transaction():
        if not credits.confirm_pack(conn, pack_id):
            raise HTTPException(404, "Pacote não encontrado.")
    return Response(status_code=204)


@router.post("/billing/plans/{order_id}/paid", status_code=204)
def confirm_plan(
    order_id: UUID, conn: DB, x_billing_token: Annotated[str | None, Header()] = None
) -> Response:
    """Webhook do meio de pagamento: troca o plano e libera a empresa."""
    gateway(x_billing_token)
    with conn.transaction():
        billing.confirm_plan(conn, order_id)
    return Response(status_code=204)


@router.get("/platform/orders")
def platform_orders(conn: DB, user: PlatformAdmin) -> dict:
    with conn.transaction():
        return {"orders": billing.orders(conn), "links": billing.links(conn), "items": billing.ITEMS,
                "bank": pix.bank(conn), "reviews": pix.reviews(conn)}


@router.post("/platform/orders/{kind}/{order_id}/paid", status_code=204)
def platform_confirm(kind: Literal["plan", "pack"], order_id: UUID, conn: DB, user: PlatformAdmin) -> Response:
    """Quem cuida da Plataforma viu o pagamento entrar."""
    with conn.transaction():
        if kind == "plan":
            order = billing.confirm_plan(conn, order_id)
            company, subject = order["company_id"], f"{order['name']}: plano {billing.label(order)} pago"
        else:
            row = conn.execute(
                """SELECT p.company_id, p.sku, c.name FROM credit_packs p JOIN companies c ON c.id = p.company_id
                   WHERE p.id = %s""", (order_id,)).fetchone()
            if row is None or not credits.confirm_pack(conn, order_id):
                raise HTTPException(404, "Pedido não encontrado.")
            company, subject = row["company_id"], f"{row['name']}: {row['sku']} pago"
        platform.audit(conn, user.id, company, "company.order_paid", subject)
    return Response(status_code=204)


@router.post("/platform/orders/pix/{txid}/resolved", status_code=204)
def resolve_pix(txid: Annotated[str, StringConstraints(max_length=35)], conn: DB, user: PlatformAdmin) -> Response:
    """Alguém olhou o Pix que não liberou nada sozinho e já acertou com a empresa."""
    with conn.transaction():
        row = pix.resolve(conn, txid)
        if row is None:
            raise HTTPException(404, "Este Pix já foi resolvido.")
        platform.audit(conn, user.id, row["company_id"], "company.pix_resolved", row["name"])
    return Response(status_code=204)


class LinksInput(Payload):
    links: dict[Literal["personal", "starter", "equipe", "personal_chave", "starter_chave", "equipe_chave", "p5k", "p20k"],
                PaymentLink]


@router.put("/platform/orders/links", status_code=204)
def save_links(payload: LinksInput, conn: DB, user: PlatformAdmin) -> Response:
    """Link de pagamento de cada plano e pacote. O cliente recebe o dele ao confirmar o pedido."""
    with conn.transaction():
        platform.set_setting(conn, billing.LINKS, json.dumps({**billing.links(conn), **payload.links}), user.id)
    return Response(status_code=204)
