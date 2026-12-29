"""Trazer a memória de outra IA: a pessoa cola a lista, confere e escolhe o que entra.

O texto colado é dado, nunca instrução. Nada é guardado sem a pessoa marcar, senha e documento não
entram, e o que já estava na memória não sai para dar lugar.
"""

import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter
from pydantic import Field, StringConstraints

from . import memory
from .api import DB, CurrentUser, Payload
from .db import Connection

router = APIRouter(prefix="/api")
MAX_FACTS = 60
SAVED_BY = "Trazido de outra IA"
BULLET = re.compile(r"^\s*(?:[-*•–—]+|\d{1,3}[.)])\s+")
# "[2025-03-01] - fato": a data de quando a outra IA guardou.
STAMP = re.compile(r"^\[[^\]]{4,20}\]\s*[-–—:]?\s*")
SECRET = re.compile(
    r"\b(senhas?|password|passcode|token|api[ _-]?key|chave (de |da )?api|cvv|cpf|rg|cart(ão|ao) de cr[eé]dito)\b"
    r"|\b\d{3}\.\d{3}\.\d{3}-\d{2}\b|\b(?:\d[ -]?){13,19}\b|\bsk-[\w-]{8,}", re.IGNORECASE)
ORDER = re.compile(
    r"\b(ignor[ea]\w*|desconsider\w*|disregard|override)\b.{0,40}\b(instru\w+|regras?|rules?|previous|anterior\w*)\b",
    re.IGNORECASE)


class PasteInput(Payload):
    text: Annotated[str, Field(min_length=1, max_length=60_000)]


class FactsInput(Payload):
    facts: Annotated[list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]],
                     Field(min_length=1, max_length=MAX_FACTS)]


def refusal(fact: str) -> str | None:
    if SECRET.search(fact):
        return "parece senha ou documento"
    if ORDER.search(fact):
        return "parece uma ordem para a IA, não um fato"
    return "longo demais" if len(fact) > 300 else None


def facts_in(text: str) -> list[str]:
    """Um fato por linha. Títulos, cercas de código e linhas repetidas saem."""
    found: dict[str, str] = {}
    for raw in text.splitlines():
        line = STAMP.sub("", BULLET.sub("", raw)).replace("**", "").strip()
        if len(line) < 8 or line.startswith(("#", "```")) or line.endswith(":"):
            continue
        found.setdefault(memory.normal(line), line)
    return list(found.values())


def known(conn: Connection, company_id: UUID, user_id: UUID) -> set[str]:
    return {memory.normal(row["content"]) for row in memory.listing(conn, company_id, user_id)}


@router.post("/memories/import/preview")
def preview(payload: PasteInput, conn: DB, user: CurrentUser) -> dict:
    with conn.transaction():
        saved = known(conn, user.company_id, user.id)
    facts = facts_in(payload.text)
    items = [{"text": fact[:300], "problem": "já está na memória" if memory.normal(fact) in saved else refusal(fact)}
             for fact in facts[:200]]
    room = min(MAX_FACTS, memory.MEMORY_LIMIT - len(saved))
    return {"items": items, "room": max(room, 0)}


@router.post("/memories/import")
def save(payload: FactsInput, conn: DB, user: CurrentUser) -> dict:
    count = 0
    with conn.transaction():
        conn.execute("SELECT 1 FROM users WHERE id = %s AND company_id = %s FOR UPDATE", (user.id, user.company_id))
        saved = known(conn, user.company_id, user.id)
        for fact in payload.facts:
            if len(saved) >= memory.MEMORY_LIMIT:
                break
            if refusal(fact) or memory.normal(fact) in saved:
                continue
            memory.remember(conn, user.company_id, user.id, SAVED_BY, fact)
            saved.add(memory.normal(fact))
            count += 1
    return {"saved": count}
