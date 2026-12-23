"""Memória longa dos bots, por pessoa: o que ela contou ou confirmou e vale para as próximas
conversas. Cada bot lê os itens mais recentes no contexto e guarda ou apaga com remember/forget."""

import json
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
# Documentos editáveis da pessoa (AGENTS.md / MEMORY.md) e orçamento de contexto.
DOC_LIMIT = 20_000
DOC_KINDS = ("agents", "memory", "context")
DEFAULT_HISTORY_LIMIT = 80
DEFAULT_HISTORY_CHARS = 48_000
HISTORY_LIMIT_RANGE = (20, 400)
HISTORY_CHARS_RANGE = (8_000, 400_000)


def parse_context_limits(raw: str) -> tuple[int, int]:
    """Lê o JSON do orçamento de contexto; campo inválido volta ao padrão daquele campo."""
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}

    def bounded(name: str, default: int, low: int, high: int) -> int:
        try:
            value = int(data.get(name))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return default
        return min(max(value, low), high)

    return (
        bounded("history_limit", DEFAULT_HISTORY_LIMIT, *HISTORY_LIMIT_RANGE),
        bounded("history_chars", DEFAULT_HISTORY_CHARS, *HISTORY_CHARS_RANGE),
    )


def load_docs(conn: Connection, company_id: UUID, user_id: UUID) -> dict[str, str]:
    rows = conn.execute(
        "SELECT kind, content FROM agent_docs WHERE company_id = %s AND user_id = %s",
        (company_id, user_id),
    ).fetchall()
    return {row["kind"]: row["content"] for row in rows} | {"company": company_text(conn, company_id)}


def company_text(conn: Connection, company_id: UUID) -> str:
    """A ficha e as regras da agenda, como os bots leem."""
    from . import agenda, company

    rules = agenda.load(conn, company_id)
    return "\n".join(filter(None, (company.text(company.load(conn, company_id)), rules and agenda.text(rules))))


def curated(docs: dict[str, str]) -> str:
    """O que o bot recebe como memória confiável: a ficha da empresa e a memória escrita pela pessoa."""
    card = docs.get("company", "")
    own = docs.get("memory", "")
    if not card:
        return own
    return f"Ficha da empresa (escrita pelo administrador):\n{card}" + (f"\n\nMemória da pessoa:\n{own}" if own else "")


def save_doc(conn: Connection, company_id: UUID, user_id: UUID, kind: str, content: str) -> None:
    if kind not in DOC_KINDS:
        raise ValueError("Documento desconhecido.")
    content = content[:DOC_LIMIT]
    with conn.transaction():
        conn.execute(
            """INSERT INTO agent_docs (company_id, user_id, kind, content)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (company_id, user_id, kind)
               DO UPDATE SET content = EXCLUDED.content, updated_at = clock_timestamp()""",
            (company_id, user_id, kind, content),
        )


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


REMEMBER_WORDS = ("lembr", "guard", "anot", "salv", "esquec", "memoriz", "grava", "fixa")


def asked_to_remember(message: str) -> bool:
    """A pessoa pediu em palavras para guardar ("lembra que...", "anota aí")?

    Pedido explícito confirma na hora; o resto do que o bot forma vira cartão de
    confirmação e só entra no contexto dos bots depois da aprovação.
    """
    folded = unicodedata.normalize("NFD", message.casefold())
    plain = "".join(c for c in folded if not unicodedata.combining(c))
    return any(word in plain for word in REMEMBER_WORDS)


def load(
    conn: Connection, company_id: UUID, user_id: UUID, limit: int = CONTEXT_LIMIT,
    *, query: str = "", since: datetime | None = None,
) -> list[Memory]:
    keywords = terms(query)
    rows = conn.execute(
        """SELECT id, content FROM bot_memories WHERE company_id = %s AND user_id = %s
             AND status = 'confirmed'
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
        """SELECT id, content, saved_by, status, created_at FROM bot_memories
           WHERE company_id = %s AND user_id = %s ORDER BY created_at DESC, id""",
        (company_id, user_id),
    ).fetchall()


def remember(
    conn: Connection, company_id: UUID, user_id: UUID, saved_by: str, fact: str,
    *, pending: bool = False, conversation_id: UUID | None = None,
) -> tuple[str, str | None, str]:
    """Guarda o item e devolve (texto, id do item pendente ou None, fato gravado).

    pending=True: o item nasce aguardando confirmação da pessoa e fica fora da
    memória que os bots leem até a revisão (review).
    """
    fact = " ".join(fact.split())[:300]
    if len(fact) < 3:
        return "Não guardei: o item ficou curto demais.", None, fact
    with conn.transaction():
        known = conn.execute(
            "SELECT id, content, status FROM bot_memories WHERE company_id = %s AND user_id = %s",
            (company_id, user_id),
        ).fetchall()
        for row in known:
            if normal(row["content"]) == normal(fact):
                if row["status"] == "pending":
                    return f"Isso já está aguardando sua confirmação: {fact}", None, fact
                return f"Isso já estava na memória: {fact}", None, fact
        inserted = conn.execute(
            """INSERT INTO bot_memories (company_id, user_id, saved_by, content, status,
                   conversation_id)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
            (company_id, user_id, saved_by[:80], fact,
             "pending" if pending else "confirmed", conversation_id),
        ).fetchone()
        assert inserted is not None
        conn.execute(
            """DELETE FROM bot_memories WHERE id IN (
                   SELECT id FROM bot_memories WHERE company_id = %s AND user_id = %s
                   ORDER BY created_at DESC, id OFFSET %s)""",
            (company_id, user_id, MEMORY_LIMIT),
        )
    if pending:
        return f"Pedi para confirmar antes de guardar: {fact}", str(inserted["id"]), fact
    return f"Guardei na memória: {fact}", None, fact


def review(
    conn: Connection, company_id: UUID, user_id: UUID, memory_id: UUID, approve: bool,
) -> tuple[str, int | None] | None:
    """Aprova (o item entra na memória) ou recusa (o item sai). Devolve (status, message_id)."""
    with conn.transaction():
        if approve:
            row = conn.execute(
                """UPDATE bot_memories SET status = 'confirmed'
                   WHERE id = %s AND company_id = %s AND user_id = %s AND status = 'pending'
                   RETURNING message_id""",
                (memory_id, company_id, user_id),
            ).fetchone()
            return ("confirmed", row["message_id"]) if row is not None else None
        row = conn.execute(
            """DELETE FROM bot_memories
               WHERE id = %s AND company_id = %s AND user_id = %s AND status = 'pending'
               RETURNING message_id""",
            (memory_id, company_id, user_id),
        ).fetchone()
        return ("rejected", row["message_id"]) if row is not None else None


def forget(conn: Connection, company_id: UUID, user_id: UUID, memory: Memory) -> str:
    with conn.transaction():
        gone = conn.execute(
            "DELETE FROM bot_memories WHERE id = %s AND company_id = %s AND user_id = %s RETURNING id",
            (memory.id, company_id, user_id),
        ).fetchone()
    return f"Apaguei da memória: {memory.text}" if gone else "Esse item já não estava na memória."
