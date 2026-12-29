"""Treino: um cliente simulado pergunta, o bot rascunha e a pessoa aprova na fila de aprovações.

É a primeira resposta sem conectar nada. Nenhuma mensagem sai do ZaiZai.
"""

import re
from typing import Any
from uuid import UUID

from . import company, inbox
from .db import Connection

CUSTOMER = "Cliente de teste"
ASKS: dict[str, str] = {
    "": "Oi! Quanto custa e tem horário amanhã?",
    "products": "Oi! Ainda tem? Quanto fica com a entrega?",
    "services": "Oi! Quanto fica o serviço e quando vocês conseguem me atender?",
    "both": "Oi! Quanto custa e tem horário amanhã?",
}


def question(card: company.CompanyProfile) -> str:
    """O cliente pergunta por algo que a própria empresa vende."""
    priced = next((line for line in card.services.splitlines() if "R$" in line), "")
    item = re.split(r"\s*(?:—|–| - |:|R\$)\s*", priced)[0].strip().lower()
    if not item or len(item) > 60:
        return ASKS[card.sells]
    return f"Oi! Queria saber o preço de {item}. {'Ainda tem?' if card.sells == 'products' else 'Tem horário esta semana?'}"


def bot_for(conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID | None) -> dict[str, Any] | None:
    """O bot pedido ou, sem pedido, quem atende: primeiro o de mensagens, depois o mais antigo."""
    return conn.execute(
        """SELECT id, name, instructions, focus, tone, model_tier, skills FROM bots
           WHERE company_id = %s AND user_id = %s AND (%s::uuid IS NULL OR id = %s)
           ORDER BY focus = 'messages' DESC, created_at, name LIMIT 1""",
        (company_id, user_id, bot_id, bot_id)).fetchone()


def waiting(conn: Connection, company_id: UUID, user_id: UUID) -> UUID | None:
    row = conn.execute(
        "SELECT id FROM practice_replies WHERE company_id = %s AND user_id = %s AND status = 'pending'",
        (company_id, user_id)).fetchone()
    return row["id"] if row else None


def save(conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID, message: str, draft: str) -> UUID:
    """Dois toques ao mesmo tempo ficam com um treino só."""
    row = conn.execute(
        """INSERT INTO practice_replies (company_id, user_id, bot_id, message, draft) VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (user_id) WHERE status = 'pending' DO NOTHING RETURNING id""",
        (company_id, user_id, bot_id, message, draft)).fetchone()
    found = row["id"] if row else waiting(conn, company_id, user_id)
    assert found is not None
    return found


def items(conn: Connection, who: dict[str, Any]) -> list[inbox.Item]:
    rows = conn.execute(
        f"""SELECT c.id, c.message, c.draft, c.created_at, c.bot_id, b.name AS bot_name, t.name AS space
            FROM practice_replies c JOIN bots b ON b.id = c.bot_id
            LEFT JOIN team_spaces t ON t.owner_id = c.user_id
            WHERE c.status = 'pending' AND c.company_id = %(company)s AND {inbox.OWNERS}""", who).fetchall()
    return [inbox.Item(
        id=f"{inbox.PRACTICE}{row['id']}", kind="draft_reply", action="practice",
        bot=inbox.ItemBot(id=row["bot_id"], name=row["bot_name"]), space=row["space"], customer=CUSTOMER,
        title=row["message"], body=row["draft"], editable=True, created_at=row["created_at"],
        why="Conversa de treino. Aprovar guarda o exemplo para o bot e não envia nada a ninguém.",
    ) for row in rows]
