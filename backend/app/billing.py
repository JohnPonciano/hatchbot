"""Planos à venda e os pedidos da empresa: escolher, desistir, pagar e liberar.

Nada muda na empresa quando ela pede: o plano e os créditos só valem quando o pagamento é confirmado,
pela Plataforma ou pelo aviso do meio de pagamento.
"""

import json
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from . import credits, enterprise, trial
from .db import Connection
from .platform import get_setting

# Na ordem da página de vendas (planos.js, em xunseen.com). Mudou lá, mude aqui. O preço é por mês, com a IA inclusa.
PRICES = {"personal": 9_900, "starter": 14_900, "equipe": 39_990}
# "Com minha chave de IA": a mesma plataforma, sem créditos. A empresa paga o consumo ao provedor dela.
OWN_KEY_PRICES = {"personal": 8_990, "starter": 9_790, "equipe": 29_990}
# Negociados pelo WhatsApp do site: a Plataforma libera depois da conversa.
CONTACT = "https://wa.me/5511988661865"
ENTERPRISE = {"price_cents": 374_900, "own_key_cents": 299_900, "monthly_credits": 60_000, "users": 50, "machines": 6}
EXTRAS = (
    {"label": "+1 bot", "price_cents": 1_990},
    {"label": "+1 computador (uso de até 40 h/mês)", "price_cents": 3_990},
    {"label": "+1 computador sempre ligado", "price_cents": 7_900},
    {"label": "+1 usuário", "price_cents": 4_900},
)
OWN_KEY = "_chave"
# Link de pagamento de cada item, preenchido na Plataforma. Vazio: o pedido espera o link da empresa.
LINKS = "checkout_links"
ITEMS = {**{plan: enterprise.PLANS[plan]["label"] for plan in PRICES},
         **{plan + OWN_KEY: f"{enterprise.PLANS[plan]['label']} com chave própria" for plan in OWN_KEY_PRICES},
         **{sku: pack.label for sku, pack in credits.PACKS.items()}}


def links(conn: Connection) -> dict[str, str]:
    saved = json.loads(get_setting(conn, LINKS) or "{}")
    return {item: saved.get(item, "") for item in ITEMS}


def item(order: dict[str, Any]) -> str:
    return order["plan"] + (OWN_KEY if order["own_key"] and order["plan"] != "custom" else "")


def label(order: dict[str, Any]) -> str:
    return order["terms"]["label"] if order["plan"] == "custom" else ITEMS[item(order)]


def offer_for(company: dict[str, Any]) -> dict[str, Any] | None:
    """O plano sob medida que a empresa pode pagar: a proposta nova ou, atrasada, o que ela já tem."""
    renew = company["custom_plan"] if company["plan"] == "custom" and company["plan_status"] != "active" else None
    return company["plan_offer"] or renew


def usage(conn: Connection, company_id: UUID) -> dict[str, int]:
    row = conn.execute(
        """SELECT (SELECT count(*) FROM bots WHERE company_id = %(id)s) AS bots,
                  (SELECT count(*) FROM users WHERE company_id = %(id)s AND disabled_at IS NULL AND NOT is_space) AS users""",
        {"id": company_id}).fetchone()
    assert row is not None
    return dict(row)


def open_order(conn: Connection, company_id: UUID) -> dict[str, Any] | None:
    return conn.execute(
        """SELECT id, plan, own_key, terms, price_cents, created_at, paid_at, cancelled_at FROM plan_orders
           WHERE company_id = %s AND paid_at IS NULL AND cancelled_at IS NULL""", (company_id,)).fetchone()


def catalog() -> dict[str, Any]:
    """Os planos à venda e quanto rendem. É a única conta: app e site leem daqui."""
    per_reply = credits.reply_cost("equilibrado")
    return {"per_reply": per_reply, "plans": [
        {"id": plan, "price_cents": price, "own_key_cents": OWN_KEY_PRICES[plan], **{key: enterprise.PLANS[plan][key] for key in
         ("label", "monthly_credits", "bots", "users", "machines")},
         "replies": int(enterprise.PLANS[plan]["monthly_credits"] / per_reply)} for plan, price in PRICES.items()],
        "enterprise": ENTERPRISE, "extras": EXTRAS, "contact": CONTACT}


def view(conn: Connection, company_id: UUID) -> dict[str, Any]:
    """A página de planos: o que está à venda, o plano de hoje e o pedido aberto."""
    company = conn.execute(
        "SELECT plan, plan_status, own_key, payment_link, custom_plan, plan_offer FROM companies WHERE id = %s", (company_id,)).fetchone()
    assert company is not None
    limits = enterprise.company_limits(conn, company_id)
    per_reply = credits.reply_cost("equilibrado")
    from . import pix

    order = open_order(conn, company_id)
    link = links(conn)
    paid = conn.execute(
        """SELECT id, plan, own_key, terms FROM plan_orders WHERE company_id = %s
               AND paid_at > clock_timestamp() - interval '10 minutes' ORDER BY paid_at DESC LIMIT 1""", (company_id,)).fetchone()
    offer = offer_for(company)
    return {
        "current": {**limits, "replies": int(limits["monthly_credits"] / per_reply),
                    "own_key": company["own_key"], "for_sale": company["plan"] in PRICES,
                    "price_cents": company["custom_plan"]["price_cents"] if company["plan"] == "custom" else None},
        # Sem proposta nova, o que aparece é o próprio plano, para pagar de novo.
        "renew": bool(offer and not company["plan_offer"]),
        "offer": offer and {**offer, "replies": int(offer["monthly_credits"] / per_reply)},
        **catalog(),
        "usage": usage(conn, company_id),
        # Pix automático ligado: o código aparece no pedido, e o pagamento libera sozinho.
        "pix": pix.on(conn, company_id),
        "paid": paid and {"id": paid["id"], "label": label(paid)},
        "order": order and {
            "id": order["id"], "plan": order["plan"], "own_key": order["own_key"], "label": label(order),
            "price_cents": order["price_cents"], "created_at": order["created_at"],
            "state": credits.order_state(order), "link": link.get(item(order)) or company["payment_link"],
            "pix": pix.charge_of(conn, company_id, order["id"])},
    }


def request_plan(conn: Connection, company_id: UUID, user_id: UUID, plan: str, own_key: bool = False) -> None:
    """Abre o pedido. Um pedido anterior ainda aberto é trocado por este."""
    company = conn.execute(
        "SELECT plan, plan_status, own_key, extra_bots, extra_seats, custom_plan, plan_offer FROM companies WHERE id = %s FOR UPDATE",
        (company_id,)).fetchone()
    assert company is not None
    used, terms = usage(conn, company_id), None
    if plan == "custom":
        terms = offer_for(company)
        if terms is None:
            raise HTTPException(409, "Não há proposta aberta para a sua empresa.")
        base, own_key, price = terms, terms["own_key"], terms["price_cents"]
        seats, bots = terms["users"], terms["bots"]
    else:
        if (company["plan"], company["own_key"]) == (plan, own_key) and company["plan_status"] == "active":
            raise HTTPException(409, "Este já é o seu plano.")
        base, price = enterprise.PLANS[plan], (OWN_KEY_PRICES if own_key else PRICES)[plan]
        # O que a empresa contratou à parte continua valendo no plano novo.
        seats, bots = base["users"] + company["extra_seats"], base["bots"] + company["extra_bots"]
    if seats is not None and used["users"] > seats:
        raise HTTPException(409, f"O plano {base['label']} é para até {seats} "
                                 f"{'pessoa' if seats == 1 else 'pessoas'} e a empresa tem {used['users']}. "
                                 "Suspenda alguém em Empresa antes de trocar.")
    if used["bots"] > bots:
        raise HTTPException(409, f"O plano {base['label']} vai até {bots} bots e a empresa tem {used['bots']}. "
                                 "Apague alguns antes de trocar.")
    cancel_plan(conn, company_id)
    conn.execute(
        """INSERT INTO plan_orders (company_id, requested_by, plan, own_key, price_cents, terms)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (company_id, user_id, plan, own_key, price, Jsonb(terms) if terms else None))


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
        """SELECT o.kind, o.id, o.item, o.label, o.price_cents, o.created_at, o.paid_at, o.cancelled_at,
                  c.id AS company_id, c.name AS company, u.name AS person, u.email
           FROM (SELECT 'plan' AS kind, id, plan || CASE WHEN own_key THEN '_chave' ELSE '' END AS item,
                        terms->>'label' AS label, price_cents, created_at, paid_at, cancelled_at,
                        company_id, requested_by AS person_id FROM plan_orders
                 UNION ALL
                 SELECT 'pack', id, sku, NULL, price_cents, created_at, paid_at, cancelled_at, company_id, bought_by
                 FROM credit_packs) o
           JOIN companies c ON c.id = o.company_id LEFT JOIN users u ON u.id = o.person_id
           WHERE o.paid_at IS NULL AND o.cancelled_at IS NULL ORDER BY o.created_at DESC LIMIT 200""").fetchall()
    return [{**row, "label": row["label"] or ITEMS.get(row["item"], row["item"]), "state": credits.order_state(row)} for row in rows]


def confirm_plan(conn: Connection, order_id: UUID) -> dict[str, Any]:
    """O pagamento do plano entrou: troca o plano e libera a empresa. Repetir não muda nada."""
    order = conn.execute(
        """SELECT o.company_id, o.plan, o.own_key, o.terms, o.paid_at, o.cancelled_at, c.name, c.trial_ends_at, c.payment_link
           FROM plan_orders o JOIN companies c ON c.id = o.company_id WHERE o.id = %s FOR UPDATE""",
        (order_id,)).fetchone()
    if order is None:
        raise HTTPException(404, "Pedido não encontrado.")
    if order["cancelled_at"]:
        raise HTTPException(409, "Este pedido foi cancelado. Mude o plano na ficha da empresa.")
    if not order["paid_at"]:
        conn.execute("UPDATE plan_orders SET paid_at = clock_timestamp() WHERE id = %s", (order_id,))
        if order["plan"] == "custom":
            from .custom_plans import activate

            activate(conn, order["company_id"], order["terms"])
        else:
            conn.execute("UPDATE companies SET plan = %s, own_key = %s, monthly_credits = %s WHERE id = %s",
                         (order["plan"], order["own_key"],
                          0 if order["own_key"] else enterprise.PLANS[order["plan"]]["monthly_credits"], order["company_id"]))
        trial.change(conn, order["company_id"], "active", None, order["payment_link"])
    return order
