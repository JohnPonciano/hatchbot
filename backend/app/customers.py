"""O que os bots sabem de cada cliente final: anotações com dono, prazo e botão de apagar.

O escopo é a pessoa ou o espaço: outro espaço da mesma empresa não vê. A anotação só chega ao modelo
quando a mensagem cita o cliente, e passa do prazo da empresa sozinha.
"""

import hashlib
import re
from typing import Any
from uuid import UUID

from .db import Connection
from .providers import normalize

MAX_NOTES = 30
MAX_CUSTOMERS = 1000
KEEP_DAYS = (30, 90, 180, 365)


class CustomerError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def key(name: str) -> str:
    """Emoji e pontuação contam: “Maria 🔴” e “Maria 🟢” são duas pessoas."""
    return " ".join(normalize(name).split())


def _hash(name: str) -> str:
    return hashlib.sha256(key(name).encode()).hexdigest()


def mentions(text: str, name: str) -> bool:
    return bool(key(name)) and re.search(rf"(?<!\w){re.escape(key(name))}(?!\w)", key(text)) is not None


def ensure(conn: Connection, company_id: UUID, user_id: UUID, name: str) -> UUID:
    name = " ".join(name.split())[:120]
    if len(key(name)) < 2:
        raise CustomerError(422, "Escreva o nome do cliente como aparece no WhatsApp.")
    # A linha do dono serializa duas criações ao mesmo tempo: o limite vale.
    conn.execute("SELECT 1 FROM users WHERE id = %s AND company_id = %s FOR UPDATE", (user_id, company_id))
    row = conn.execute("SELECT id FROM customers WHERE company_id = %s AND user_id = %s AND key = %s",
                       (company_id, user_id, key(name))).fetchone()
    if row is None:
        count = conn.execute("SELECT count(*) AS n FROM customers WHERE company_id = %s AND user_id = %s",
                             (company_id, user_id)).fetchone()
        if count and count["n"] >= MAX_CUSTOMERS:
            raise CustomerError(409, f"São até {MAX_CUSTOMERS} clientes na memória. Apague algum para guardar outro.")
        row = conn.execute("INSERT INTO customers (company_id, user_id, name, key) VALUES (%s, %s, %s, %s) RETURNING id",
                           (company_id, user_id, name, key(name))).fetchone()
    assert row is not None
    return row["id"]


def note(conn: Connection, company_id: UUID, user_id: UUID, name: str, content: str, by: str) -> str:
    from .memory_import import refusal

    content = " ".join(content.split())
    if len(content) < 3:
        raise CustomerError(422, "A anotação ficou curta demais.")
    if problem := refusal(content):
        raise CustomerError(422, f"Não guardei: {problem}.")
    customer = ensure(conn, company_id, user_id, name)
    conn.execute(
        """INSERT INTO customer_notes (customer_id, content, saved_by) SELECT %(c)s, %(text)s, %(by)s
           WHERE NOT EXISTS (SELECT 1 FROM customer_notes WHERE customer_id = %(c)s AND lower(content) = lower(%(text)s))""",
        {"c": customer, "text": content, "by": by[:80]})
    conn.execute("""DELETE FROM customer_notes WHERE id IN (
                        SELECT id FROM customer_notes WHERE customer_id = %s ORDER BY created_at DESC, id OFFSET %s)""",
                 (customer, MAX_NOTES))
    return content


NOTES = """SELECT n.id, n.customer_id, n.content, n.saved_by, n.created_at,
                  n.created_at + co.customer_memory_days * interval '1 day' AS expires_at
           FROM customer_notes n JOIN customers c ON c.id = n.customer_id JOIN companies co ON co.id = c.company_id
           WHERE c.company_id = %s AND c.user_id = %s
               AND n.created_at > clock_timestamp() - co.customer_memory_days * interval '1 day'
           ORDER BY n.created_at DESC, n.id"""


def cited(conn: Connection, company_id: UUID, user_id: UUID, text: str, limit: int = 3) -> list[dict[str, Any]]:
    """Os clientes que a mensagem cita pelo nome, com o que se sabe de cada um."""
    rows = [row for row in conn.execute(
        "SELECT id, name FROM customers WHERE company_id = %s AND user_id = %s ORDER BY length(key) DESC",
        (company_id, user_id)).fetchall() if mentions(text, row["name"])][:limit]
    if not rows:
        return []
    notes = conn.execute(NOTES, (company_id, user_id)).fetchall()
    return [{**row, "notes": [item["content"] for item in notes if item["customer_id"] == row["id"]][:10]} for row in rows]


def listing(conn: Connection, company_id: UUID, user_id: UUID) -> list[dict[str, Any]]:
    from . import memory

    rows = conn.execute("SELECT id, name, created_at FROM customers WHERE company_id = %s AND user_id = %s ORDER BY key",
                        (company_id, user_id)).fetchall()
    notes = conn.execute(NOTES, (company_id, user_id)).fetchall()
    follows = conn.execute(
        """SELECT f.id, f.customer_id, f.kind, f.status, f.stop_reason, f.attempts, cardinality(f.texts) AS total,
                  f.next_at, f.sent_at, b.name AS bot_name, EXISTS (
                      SELECT 1 FROM approvals a JOIN conversations v ON v.id = a.conversation_id
                      WHERE a.payload->>'followup' = f.id::text AND a.status = 'pending'
                          AND a.message_id > v.cleared_through_message_id) AS waiting
           FROM followups f JOIN bots b ON b.id = f.bot_id WHERE f.company_id = %s AND f.user_id = %s
           ORDER BY f.status <> 'active', f.updated_at DESC""", (company_id, user_id)).fetchall()
    blocked = {row["key_hash"] for row in conn.execute(
        "SELECT key_hash FROM customer_optouts WHERE company_id = %s AND user_id = %s", (company_id, user_id)).fetchall()}
    general = memory.listing(conn, company_id, user_id) if rows else []

    def of(items: list[dict], customer: UUID) -> list[dict[str, Any]]:
        return [{name: value for name, value in item.items() if name != "customer_id"}
                for item in items if item["customer_id"] == customer]

    return [{**row, "notes": of(notes, row["id"]), "followups": of(follows, row["id"])[:6], "blocked": _hash(row["name"]) in blocked,
             # A memória geral também pode citar o cliente: a tela mostra antes de apagar junto.
             "mentions": [{"id": item["id"], "content": item["content"]} for item in general
                          if mentions(item["content"], row["name"])]} for row in rows]


def one(conn: Connection, company_id: UUID, user_id: UUID, customer_id: UUID) -> dict[str, Any]:
    row = conn.execute("SELECT id, name FROM customers WHERE id = %s AND company_id = %s AND user_id = %s FOR UPDATE",
                       (customer_id, company_id, user_id)).fetchone()
    if row is None:
        raise CustomerError(404, "Cliente não encontrado.")
    return row


def forget(conn: Connection, company_id: UUID, user_id: UUID, customer_id: UUID, memories: list[UUID]) -> None:
    """Apaga tudo o que os bots guardam do cliente. O acompanhamento para e a aprovação aberta fecha."""
    from . import followups, memory

    customer = one(conn, company_id, user_id, customer_id)
    followups.close_cards(conn, "f.customer_id = %s", (customer_id,))
    conn.execute("DELETE FROM customers WHERE id = %s", (customer_id,))
    for item in memory.listing(conn, company_id, user_id):
        if item["id"] in memories and mentions(item["content"], customer["name"]):
            memory.drop(conn, company_id, user_id, item["id"])


def forget_all(conn: Connection, company_id: UUID, user_id: UUID | None) -> int:
    """user_id None: a empresa inteira, com todos os espaços."""
    from . import followups

    mine = "f.company_id = %(company)s AND (%(user)s::uuid IS NULL OR f.user_id = %(user)s)"
    where = {"company": company_id, "user": user_id}
    followups.close_cards(conn, mine, where)
    return conn.execute(f"DELETE FROM customers f WHERE {mine}", where).rowcount


def opted_out(conn: Connection, company_id: UUID, user_id: UUID, name: str) -> bool:
    return conn.execute("SELECT 1 FROM customer_optouts WHERE company_id = %s AND user_id = %s AND key_hash = %s",
                        (company_id, user_id, _hash(name))).fetchone() is not None


def set_optout(conn: Connection, company_id: UUID, user_id: UUID, name: str, out: bool) -> None:
    if out:
        conn.execute("INSERT INTO customer_optouts (company_id, user_id, key_hash) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                     (company_id, user_id, _hash(name)))
    else:
        conn.execute("DELETE FROM customer_optouts WHERE company_id = %s AND user_id = %s AND key_hash = %s",
                     (company_id, user_id, _hash(name)))


def expire(conn: Connection) -> None:
    """Tira de verdade o que passou do prazo, e o cliente de quem não sobrou nada."""
    old = "< clock_timestamp() - co.customer_memory_days * interval '1 day'"
    conn.execute(f"""DELETE FROM customer_notes n USING customers c, companies co
                     WHERE c.id = n.customer_id AND co.id = c.company_id AND n.created_at {old}""")
    conn.execute(f"""DELETE FROM followups f USING companies co
                     WHERE co.id = f.company_id AND f.status <> 'active' AND f.updated_at {old}""")
    conn.execute("""DELETE FROM customers c WHERE c.created_at < clock_timestamp() - interval '1 day'
                        AND NOT EXISTS (SELECT 1 FROM customer_notes n WHERE n.customer_id = c.id)
                        AND NOT EXISTS (SELECT 1 FROM followups f WHERE f.customer_id = c.id)""")
