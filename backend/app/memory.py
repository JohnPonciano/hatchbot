"""Memória longa dos bots, por pessoa: o que ela contou ou confirmou e vale para as próximas
conversas. Cada bot lê os itens mais recentes no contexto e guarda ou apaga com remember/forget."""

from uuid import UUID

from .db import Connection
from .providers import Memory

# Itens guardados por pessoa: passando disso, os mais antigos saem.
MEMORY_LIMIT = 200
# Itens que vão no contexto de cada chamada (os mais recentes).
CONTEXT_LIMIT = 40


def normal(text: str) -> str:
    return " ".join(text.casefold().split())


def load(conn: Connection, company_id: UUID, user_id: UUID, limit: int = CONTEXT_LIMIT) -> list[Memory]:
    rows = conn.execute(
        """SELECT id, content FROM bot_memories WHERE company_id = %s AND user_id = %s
           ORDER BY created_at DESC, id LIMIT %s""",
        (company_id, user_id, limit),
    ).fetchall()
    return [Memory(n=index, text=row["content"], id=str(row["id"])) for index, row in enumerate(rows, 1)]


def listing(conn: Connection, company_id: UUID, user_id: UUID) -> list[dict]:
    return conn.execute(
        """SELECT id, content, saved_by, created_at FROM bot_memories
           WHERE company_id = %s AND user_id = %s ORDER BY created_at DESC, id""",
        (company_id, user_id),
    ).fetchall()


def remember(conn: Connection, company_id: UUID, user_id: UUID, saved_by: str, fact: str) -> str:
    fact = " ".join(fact.split())[:300]
    if len(fact) < 3:
        return "Não guardei: o item ficou curto demais."
    with conn.transaction():
        known = conn.execute(
            "SELECT content FROM bot_memories WHERE company_id = %s AND user_id = %s",
            (company_id, user_id),
        ).fetchall()
        if any(normal(row["content"]) == normal(fact) for row in known):
            return f"Isso já estava na memória: {fact}"
        conn.execute(
            """INSERT INTO bot_memories (company_id, user_id, saved_by, content)
               VALUES (%s, %s, %s, %s)""",
            (company_id, user_id, saved_by[:80], fact),
        )
        conn.execute(
            """DELETE FROM bot_memories WHERE id IN (
                   SELECT id FROM bot_memories WHERE company_id = %s AND user_id = %s
                   ORDER BY created_at DESC, id OFFSET %s)""",
            (company_id, user_id, MEMORY_LIMIT),
        )
    return f"Guardei na memória: {fact}"


def forget(conn: Connection, company_id: UUID, user_id: UUID, memory: Memory) -> str:
    with conn.transaction():
        gone = conn.execute(
            "DELETE FROM bot_memories WHERE id = %s AND company_id = %s AND user_id = %s RETURNING id",
            (memory.id, company_id, user_id),
        ).fetchone()
    return f"Apaguei da memória: {memory.text}" if gone else "Esse item já não estava na memória."
