"""Rotas do treino com um cliente simulado."""

from uuid import UUID

from fastapi import APIRouter, HTTPException

from . import company, events, inbox, practice
from .api import DB, BotId, CurrentUser, Payload, User, conversation_for, post
from .company_api import with_ai
from .db import Connection
from .providers import BotProfile, DraftContext

router = APIRouter(prefix="/api/practice")


class PracticeInput(Payload):
    bot_id: BotId | None = None


@router.post("")
def start(payload: PracticeInput, conn: DB, user: CurrentUser) -> dict:
    """Cria a pergunta e o rascunho e deixa na fila. Com um treino esperando, devolve o mesmo."""
    with conn.transaction():
        found = practice.waiting(conn, user.company_id, user.id)
        bot = practice.bot_for(conn, user.company_id, user.id, payload.bot_id)
        card = company.load_for(conn, user.company_id, user.id)
    if found is None:
        if bot is None:
            raise HTTPException(409, "Crie um bot antes de treinar uma resposta.")
        message = practice.question(card)
        bot_id = bot.pop("id")
        context = DraftContext(bot=BotProfile(**bot).with_skills(), url="", title="Mensagem de cliente",
                               text=message, company=company.text(card))
        result = with_ai(conn, user, bot["model_tier"], bot_id, "suggest", lambda provider: provider.draft_reply(context))
        with conn.transaction():
            found = practice.save(conn, user.company_id, user.id, bot_id, message, result.draft)
    return {"id": f"{inbox.PRACTICE}{found}"}


def decide(conn: Connection, user: User, practice_id: UUID, decision: str, edited: str | None) -> dict:
    """Decisão da fila. `user` é a pessoa; o treino pode ser de um espaço dela."""
    from dataclasses import replace

    from .inbox_api import taken

    row = conn.execute(
        f"""SELECT c.id, c.status, c.message, c.draft, c.user_id, c.bot_id, b.name AS bot_name
            FROM practice_replies c JOIN bots b ON b.id = c.bot_id
            WHERE c.id = %(id)s AND c.company_id = %(company)s AND {inbox.OWNERS} FOR UPDATE OF c""",
        {"id": practice_id, "company": user.company_id, "person": user.id}).fetchone()
    if row is None:
        raise HTTPException(404, "Pedido não encontrado.")
    if row["status"] != "pending":
        raise taken(row["status"], None)
    text = edited or row["draft"]
    status = "rejected" if decision == "reject" else "approved"
    conn.execute("UPDATE practice_replies SET status = %s, draft = %s, decided_at = clock_timestamp() WHERE id = %s",
                 (status, text, practice_id))
    changed = text != row["draft"]
    if changed:
        inbox.save_edit(conn, row["draft"], text, user.id, row["bot_id"], practice_id=practice_id)
    if status == "approved":
        # O exemplo fica na conversa do bot: é de lá que ele aprende o jeito de responder.
        conversation = conversation_for(conn, replace(user, id=row["user_id"], person_id=user.id), row["bot_id"])
        conn.execute("INSERT INTO messages (conversation_id, role, content) VALUES (%s, 'user', %s)",
                     (conversation, f"Treino: um cliente escreveu “{row['message']}”. Como respondo?"))
        post(conn, conversation, text, row["bot_name"])
        # No painel do dono dos bots: em espaço, é o espaço, e não quem aprovou.
        events.emit(conn, user.company_id, row["user_id"], "draft_edited" if changed else "draft_approved",
                    row["bot_id"], simulated=True)
    return {"id": f"{inbox.PRACTICE}{practice_id}", "status": status}
