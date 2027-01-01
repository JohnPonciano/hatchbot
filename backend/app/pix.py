"""Pix dos pedidos: cria a cobrança no banco, confere o pagamento e libera o plano ou os créditos.

O worker pergunta ao banco. Não há aviso de entrada (webhook): o do C6 vem sem assinatura e não provaria nada.
Só a resposta do banco, com o valor certo, confirma um pedido.
"""

import json
import logging
import threading
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from . import billing, c6, credits, qr
from .db import Connection, connect

logger = logging.getLogger(__name__)
BANK = "pix_bank"
OPEN = "status IN ('new', 'waiting')"
# Pedido aberto sem cobrança. No sandbox ninguém paga de verdade: só vale para a empresa da Plataforma.
MISSING = f"""
INSERT INTO pix_charges (txid, company_id, plan_order_id, pack_id, price_cents)
SELECT replace(gen_random_uuid()::text, '-', ''), o.company_id, o.plan_order_id, o.pack_id, o.price_cents
FROM (SELECT company_id, id AS plan_order_id, NULL::uuid AS pack_id, price_cents, created_at, paid_at, cancelled_at FROM plan_orders
      UNION ALL
      SELECT company_id, NULL, id, price_cents, created_at, paid_at, cancelled_at FROM credit_packs) o
WHERE o.paid_at IS NULL AND o.cancelled_at IS NULL AND o.price_cents > 0
    AND o.created_at > clock_timestamp() - interval '{credits.ORDER_DAYS} days'
    AND (%(real)s OR EXISTS (SELECT 1 FROM users u WHERE u.company_id = o.company_id AND u.platform_admin))
    AND NOT EXISTS (SELECT 1 FROM pix_charges p WHERE p.plan_order_id = o.plan_order_id OR p.pack_id = o.pack_id)
ON CONFLICT DO NOTHING"""
# Reserva a vez antes de falar com o banco, que fica fora da transação. Pedido cancelado passa na frente:
# o código dele precisa parar de valer.
CLAIM = f"""
UPDATE pix_charges SET next_check_at = clock_timestamp() + interval '1 minute'
WHERE txid = (SELECT txid FROM pix_charges p WHERE {OPEN} AND (next_check_at <= clock_timestamp() OR attempts = 0 AND (
                  EXISTS (SELECT 1 FROM plan_orders o WHERE o.id = p.plan_order_id AND (o.paid_at IS NOT NULL OR o.cancelled_at IS NOT NULL))
                  OR EXISTS (SELECT 1 FROM credit_packs k WHERE k.id = p.pack_id AND (k.paid_at IS NOT NULL OR k.cancelled_at IS NOT NULL))))
              ORDER BY next_check_at LIMIT 1 FOR UPDATE SKIP LOCKED)
RETURNING txid"""
READ = """
SELECT p.*, coalesce(o.created_at, k.created_at) AS ordered_at, coalesce(o.paid_at, k.paid_at) AS order_paid_at,
       coalesce(o.cancelled_at, k.cancelled_at) AS order_cancelled_at, o.plan, o.own_key, o.terms, k.sku,
       clock_timestamp() AS now
FROM pix_charges p LEFT JOIN plan_orders o ON o.id = p.plan_order_id LEFT JOIN credit_packs k ON k.id = p.pack_id
WHERE p.txid = %s"""


def bank(conn: Connection) -> dict[str, Any] | None:
    """Como está a ligação com o banco. None: Pix automático desligado."""
    row = conn.execute("SELECT value, updated_at FROM platform_settings WHERE key = %s", (BANK,)).fetchone()
    return {**json.loads(row["value"]), "checked_at": row["updated_at"]} if row else None


def note_bank(conn: Connection, env: str | None, error: str = "") -> None:
    with conn.transaction():
        if env is None:
            conn.execute("DELETE FROM platform_settings WHERE key = %s", (BANK,))
            return
        conn.execute(
            """INSERT INTO platform_settings (key, value) VALUES (%s, %s)
               ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = clock_timestamp()""",
            (BANK, json.dumps({"env": env, "ok": not error, "error": error})))


def on(conn: Connection, company_id: UUID) -> bool:
    """Se um pedido desta empresa vai ganhar código. No sandbox, só o da Plataforma."""
    state = bank(conn)
    return bool(state and state["ok"] and (state["env"] == "producao" or conn.execute(
        "SELECT 1 FROM users WHERE company_id = %s AND platform_admin", (company_id,)).fetchone()))


def charge_of(conn: Connection, company_id: UUID, order_id: UUID) -> dict[str, str] | None:
    """O código para pagar este pedido. Abrir a tela adianta a próxima conferência."""
    row = conn.execute(
        """UPDATE pix_charges SET next_check_at = CASE WHEN attempts = 0
               THEN least(next_check_at, checked_at + interval '10 seconds') ELSE next_check_at END
           WHERE company_id = %s AND (plan_order_id = %s OR pack_id = %s) AND status = 'waiting' RETURNING code""",
        (company_id, order_id, order_id)).fetchone()
    return {"code": row["code"], "qr": qr.image(row["code"])} if row and row["code"] else None


def reviews(conn: Connection) -> list[dict[str, Any]]:
    """Dinheiro que entrou e não liberou nada sozinho."""
    return conn.execute(
        """SELECT p.txid, p.price_cents, p.note, p.checked_at, c.id AS company_id, c.name AS company
           FROM pix_charges p JOIN companies c ON c.id = p.company_id
           WHERE p.status = 'review' ORDER BY p.checked_at DESC LIMIT 100""").fetchall()


def resolve(conn: Connection, txid: str) -> dict[str, Any] | None:
    return conn.execute(
        """UPDATE pix_charges p SET status = 'paid' FROM companies c
           WHERE p.txid = %s AND p.status = 'review' AND c.id = p.company_id RETURNING p.company_id, c.name""",
        (txid,)).fetchone()


def received(found: dict[str, Any]) -> tuple[Decimal, str | None]:
    """Quanto entrou, descontado o que já voltou, e o identificador do pagamento."""
    total, ident = Decimal(0), None
    for item in found.get("pix") or []:
        total += Decimal(str(item["valor"]))
        ident = ident or item.get("endToEndId")
        for back in item.get("devolucoes") or []:
            if back.get("status") == "DEVOLVIDO":
                total -= Decimal(str(back["valor"]))
    return total, ident


def finish(conn: Connection, txid: str, status: str, note: str = "", ident: str | None = None) -> None:
    conn.execute(
        """UPDATE pix_charges SET status = %s, note = %s, end_to_end_id = coalesce(%s, end_to_end_id), attempts = 0,
               checked_at = clock_timestamp() WHERE txid = %s""", (status, note, ident, txid))


def settle(conn: Connection, txid: str, found: dict[str, Any]) -> None:
    """O banco diz que foi pago. Repetir não libera duas vezes."""
    with conn.transaction():
        row = conn.execute("SELECT * FROM pix_charges WHERE txid = %s FOR UPDATE", (txid,)).fetchone()
        if row is None or row["status"] not in ("new", "waiting"):
            return
        try:
            total, ident = received(found)
        except (InvalidOperation, KeyError, TypeError, AttributeError):
            return finish(conn, txid, "review", "O C6 diz que foi pago, mas não deu para ler o valor.")
        if total * 100 != row["price_cents"]:
            return finish(conn, txid, "review", f"Entrou R$ {total:.2f}, diferente do pedido.".replace(".", ",", 1), ident)
        if row["plan_order_id"]:
            order = conn.execute("SELECT cancelled_at FROM plan_orders WHERE id = %s FOR UPDATE", (row["plan_order_id"],)).fetchone()
            if order is None or order["cancelled_at"]:
                return finish(conn, txid, "review", "Pago depois que o pedido foi cancelado ou trocado.", ident)
            billing.confirm_plan(conn, row["plan_order_id"])
        else:
            # Pacote cancelado e pago mesmo assim: quem pagou recebe os créditos.
            credits.confirm_pack(conn, row["pack_id"])
        finish(conn, txid, "paid", ident=ident)


def step(conn: Connection, client: c6.C6) -> bool:
    """Cuida de uma cobrança. Devolve se havia trabalho."""
    with conn.transaction():
        conn.execute(MISSING, {"real": client.conf.env == "producao"})
        claimed = conn.execute(CLAIM).fetchone()
        row = claimed and conn.execute(READ, (claimed["txid"],)).fetchone()
    if not row:
        return False
    try:
        handle(conn, client, row)
    except c6.BankError as exc:
        # Nada se perde: a cobrança continua com o mesmo txid e volta à fila com espera crescente.
        with conn.transaction():
            conn.execute(
                """UPDATE pix_charges SET attempts = attempts + 1, note = %s, next_check_at = clock_timestamp()
                       + least(power(2, least(attempts, 6)), 60) * interval '1 minute' WHERE txid = %s""",
                (str(exc), row["txid"]))
        note_bank(conn, client.conf.env, str(exc))
    else:
        note_bank(conn, client.conf.env)
    return True


def handle(conn: Connection, client: c6.C6, row: dict[str, Any]) -> None:
    txid, ends = row["txid"], row["ordered_at"] + timedelta(days=credits.ORDER_DAYS)
    wanted = not row["order_paid_at"] and not row["order_cancelled_at"] and row["now"] < ends
    # Uma tentativa anterior pode ter chegado ao banco mesmo sem resposta: pergunta antes de criar.
    found = client.read(txid) if row["status"] == "waiting" or row["attempts"] else None
    if found is None:
        if not wanted:
            with conn.transaction():
                return finish(conn, txid, "closed")
        item = credits.pack_label(row["sku"], 0) if row["sku"] else f"Plano {billing.label(row)}"
        found = client.create(txid, row["price_cents"], max(60, int((ends - row["now"]).total_seconds())), f"ZaiZai: {item}")
    status = found.get("status")
    if status == "CONCLUIDA":
        return settle(conn, txid, found)
    if status != "ATIVA":
        with conn.transaction():
            return finish(conn, txid, "closed", f"No C6: {str(status)[:60]}")
    if not wanted:
        client.remove(txid)
        with conn.transaction():
            return finish(conn, txid, "closed")
    code = found.get("pixCopiaECola") or row["code"]
    if not isinstance(code, str) or not code:
        raise c6.BankError("O C6 criou a cobrança sem o código Pix.")
    fresh = row["now"] - row["ordered_at"] < timedelta(hours=1)
    with conn.transaction():
        conn.execute(
            """UPDATE pix_charges SET status = 'waiting', code = %s, attempts = 0, note = '', checked_at = clock_timestamp(),
                   next_check_at = clock_timestamp() + %s * interval '1 minute' WHERE txid = %s""",
            (code, 1 if fresh else 10, txid))


def start(stop: threading.Event) -> None:
    """Thread própria: o banco lento não atrasa tarefas nem avisos."""
    threading.Thread(target=run, args=(stop,), name="pix", daemon=True).start()


def run(stop: threading.Event) -> None:
    client: c6.C6 | None = None
    while not stop.is_set():
        try:
            with connect() as conn:
                while not stop.is_set():
                    if client is None:
                        client = open_bank(conn)
                        if client is None:
                            return
                    if not step(conn, client):
                        stop.wait(2)
        except c6.BankError:
            stop.wait(300)
        except Exception:  # noqa: BLE001 - a thread não pode morrer com cobrança aberta
            logger.exception("Falha ao cuidar das cobranças Pix. Nova tentativa em 30 segundos.")
            stop.wait(30)


def open_bank(conn: Connection) -> c6.C6 | None:
    """Entra no banco ao subir, para a Plataforma ver na hora se a credencial vale."""
    env = ""
    try:
        conf = c6.config()
        if conf is None:
            note_bank(conn, None)
            return None
        env = conf.env
        client = c6.C6(conf)
        client.login()
    except c6.BankError as exc:
        logger.warning("Pix do C6 indisponível: %s", exc)
        note_bank(conn, env, str(exc))
        raise
    note_bank(conn, env)
    return client
