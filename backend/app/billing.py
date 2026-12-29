"""Planos à venda e os pedidos da empresa: escolher, desistir, pagar e liberar.

Nada muda na empresa quando ela pede: o plano e os créditos só valem quando o pagamento é confirmado,
pela Plataforma ou pelo aviso do meio de pagamento.
"""

import json
from typing import Any
from uuid import UUID

from fastapi import HTTPException

from . import credits, enterprise, trial
from .db import Connection
from .platform import get_setting

# Na ordem da página de vendas. O preço é por mês, com a IA inclusa.
PRICES = {"personal": 9_900, "starter": 14_900, "equipe": 39_990}
# Link de pagamento de cada item, preenchido na Plataforma. Vazio: o pedido espera o link da empresa.
LINKS = "checkout_links"
ITEMS = {**{plan: enterprise.PLANS[plan]["label"] for plan in PRICES},
         **{sku: pack.label for sku, pack in credits.PACKS.items()}}


def links(conn: Connection) -> dict[str, str]:
    saved = json.loads(get_setting(conn, LINKS) or "{}")
    return {item: saved.get(item, "") for item in ITEMS}


def usage(conn: Connection, company_id: UUID) -> dict[str, int]:
    row = conn.execute(
        """SELECT (SELECT count(*) FROM bots WHERE company_id = %(id)s) AS bots,
                  (SELECT count(*) FROM users WHERE company_id = %(id)s AND disabled_at IS NULL AND NOT is_space) AS users""",
        {"id": company_id}).fetchone()
    assert row is not None
    return dict(row)


def open_order(conn: Connection, company_id: UUID) -> dict[str, Any] | None:
    return conn.execute(
        """SELECT id, plan, price_cents, created_at, paid_at, cancelled_at FROM plan_orders
           WHERE company_id = %s AND paid_at IS NULL AND cancelled_at IS NULL""", (company_id,)).fetchone()


def catalog() -> dict[str, Any]:
    """Os planos à venda e quanto rendem. É a única conta: app e site leem daqui."""
    per_reply = credits.reply_cost("equilibrado")
    return {"per_reply": per_reply, "plans": [
        {"id": plan, "price_cents": price, **{key: enterprise.PLANS[plan][key] for key in
         ("label", "monthly_credits", "bots", "users", "machines")},
         "replies": int(enterprise.PLANS[plan]["monthly_credits"] / per_reply)} for plan, price in PRICES.items()]}


def view(conn: Connection, company_id: UUID) -> dict[str, Any]:
    """A página de planos: o que está à venda, o plano de hoje e o pedido aberto."""
    company = conn.execute("SELECT plan, payment_link FROM companies WHERE id = %s", (company_id,)).fetchone()
    assert company is not None
    limits = enterprise.company_limits(conn, company_id)
    per_reply = credits.reply_cost("equilibrado")
    order = open_order(conn, company_id)
    link = links(conn)
    return {
        "current": {**limits, "replies": int(limits["monthly_credits"] / per_reply),
                    "for_sale": company["plan"] in PRICES},
        **catalog(),
        "usage": usage(conn, company_id),
        "order": order and {
            "id": order["id"], "plan": order["plan"], "label": enterprise.PLANS[order["plan"]]["label"],
            "price_cents": order["price_cents"], "created_at": order["created_at"],
            "state": credits.order_state(order), "link": link.get(order["plan"]) or company["payment_link"]},
    }


def request_plan(conn: Connection, company_id: UUID, user_id: UUID, plan: str) -> None:
    """Abre o pedido. Um pedido anterior ainda aberto é trocado por este."""
    company = conn.execute(
        "SELECT plan, plan_status, extra_bots, extra_seats FROM companies WHERE id = %s FOR UPDATE", (company_id,)).fetchone()
    assert company is not None
    if company["plan"] == plan and company["plan_status"] == "active":
        raise HTTPException(409, "Este já é o seu plano.")
    base, used = enterprise.PLANS[plan], usage(conn, company_id)
    # O que a empresa contratou à parte continua valendo no plano novo.
    seats, bots = base["users"] + company["extra_seats"], base["bots"] + company["extra_bots"]
    if used["users"] > seats:
        raise HTTPException(409, f"O plano {base['label']} é para até {seats} "
                                 f"{'pessoa' if seats == 1 else 'pessoas'} e a empresa tem {used['users']}. "
                                 "Suspenda alguém em Empresa antes de trocar.")
    if used["bots"] > bots:
        raise HTTPException(409, f"O plano {base['label']} vai até {bots} bots e a empresa tem {used['bots']}. "
                                 "Apague alguns antes de trocar.")
    cancel_plan(conn, company_id)
    conn.execute("INSERT INTO plan_orders (company_id, requested_by, plan, price_cents) VALUES (%s, %s, %s, %s)",
                 (company_id, user_id, plan, PRICES[plan]))


def cancel_plan(conn: Connection, company_id: UUID) -> bool:
    return conn.execute(
        """UPDATE plan_orders SET cancelled_at = clock_timestamp()
           WHERE company_id = %s AND paid_at IS NULL AND cancelled_at IS NULL""", (company_id,)).rowcount > 0


def cancel_pack(conn: Connection, company_id: UUID, pack_id: UUID) -> bool:
    return conn.execute(
        """UPDATE credit_packs SET cancelled_at = coalesce(cancelled_at, clock_timestamp())
           WHERE id = %s AND company_id = %s AND paid_at IS NULL""", (pack_id, company_id)).rowcount > 0


def orders(conn: Connection) -> list[dict[str, Any]]:
    """O que as empresas pediram e ainda não foi pago nem cancelado, para a Plataforma."""
    rows = conn.execute(
        """SELECT o.kind, o.id, o.item, o.price_cents, o.created_at, o.paid_at, o.cancelled_at,
                  c.id AS company_id, c.name AS company, u.name AS person, u.email
           FROM (SELECT 'plan' AS kind, id, plan AS item, price_cents, created_at, paid_at, cancelled_at,
                        company_id, requested_by AS person_id FROM plan_orders
                 UNION ALL
                 SELECT 'pack', id, sku, price_cents, created_at, paid_at, cancelled_at, company_id, bought_by
                 FROM credit_packs) o
           JOIN companies c ON c.id = o.company_id LEFT JOIN users u ON u.id = o.person_id
           WHERE o.paid_at IS NULL AND o.cancelled_at IS NULL ORDER BY o.created_at DESC LIMIT 200""").fetchall()
    return [{**row, "label": ITEMS.get(row["item"], row["item"]), "state": credits.order_state(row)} for row in rows]


def confirm_plan(conn: Connection, order_id: UUID) -> dict[str, Any]:
    """O pagamento do plano entrou: troca o plano e libera a empresa. Repetir não muda nada."""
    order = conn.execute(
        """SELECT o.company_id, o.plan, o.paid_at, o.cancelled_at, c.name, c.trial_ends_at, c.payment_link
           FROM plan_orders o JOIN companies c ON c.id = o.company_id WHERE o.id = %s FOR UPDATE""",
        (order_id,)).fetchone()
    if order is None:
        raise HTTPException(404, "Pedido não encontrado.")
    if order["cancelled_at"]:
        raise HTTPException(409, "Este pedido foi cancelado. Mude o plano na ficha da empresa.")
    if not order["paid_at"]:
        conn.execute("UPDATE plan_orders SET paid_at = clock_timestamp() WHERE id = %s", (order_id,))
        conn.execute("UPDATE companies SET plan = %s, monthly_credits = %s WHERE id = %s",
                     (order["plan"], enterprise.PLANS[order["plan"]]["monthly_credits"], order["company_id"]))
        trial.change(conn, order["company_id"], "active", None, order["payment_link"])
    return order
