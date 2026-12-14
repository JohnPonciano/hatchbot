"""Memória longa dos bots, por pessoa: o que ela contou ou confirmou e vale para as próximas
conversas. Cada bot lê os itens mais recentes no contexto e guarda ou apaga com remember/forget."""

import re
import unicodedata
from datetime import datetime
from uuid import UUID

from .db import Connection
from .providers import Memory

# Itens guardados por pessoa: passando disso, os mais antigos saem.
MEMORY_LIMIT = 200
# Limite total por chamada, incluindo as lembranças recuperadas pelo assunto.
CONTEXT_LIMIT = 40


def normal(text: str) -> str:
    return " ".join(text.casefold().split())


STOP_WORDS = frozenset(
    "para como sobre isso essa esse esta este voce voces minha meus suas seus nosso nossa "
    "quero pode fazer qual quais quando onde quanto porque mais muito aqui agora tambem "
    "lembra lembrar memoria gostaria favor preciso diga mostre pela pelo pelas pelos".split()
)


def terms(text: str) -> set[str]:
    folded = unicodedata.normalize("NFD", text.casefold())
    plain = "".join(c for c in folded if not unicodedata.combining(c))
    return set(re.findall(r"[^\W_]{4,}", plain)) - STOP_WORDS


def load(
    conn: Connection, company_id: UUID, user_id: UUID, limit: int = CONTEXT_LIMIT,
    *, query: str = "", since: datetime | None = None,
) -> list[Memory]:
    keywords = terms(query)
    rows = conn.execute(
        """SELECT id, content FROM bot_memories WHERE company_id = %s AND user_id = %s
             AND created_at >= COALESCE(%s::timestamptz, '-infinity')
           ORDER BY created_at DESC, id LIMIT %s""",
        (company_id, user_id, since, MEMORY_LIMIT if keywords else limit),
    ).fetchall()
    selected = list(range(min(limit, len(rows))))
    if keywords and len(rows) > limit:
        # Em empates, prevalece o item mais novo. Uma correspondência recente já
        # ocupa uma das vagas de relevância, sem duplicar o item no contexto.
        scores = [len(keywords & terms(row["content"])) for row in rows]
        matches = sorted((i for i, score in enumerate(scores) if score),
                         key=lambda i: scores[i], reverse=True)[:min(8, limit // 5)]
        # Não remova um item relevante que já estava no fim da janela recente.
        protected = set(matches)
        recent = [i for i in selected if i not in protected]
        selected = sorted(matches + recent[:limit - len(matches)])
    # O número continua sendo a posição na lista completa, inclusive para esquecer.
    return [Memory(n=i + 1, text=rows[i]["content"], id=str(rows[i]["id"])) for i in selected]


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
