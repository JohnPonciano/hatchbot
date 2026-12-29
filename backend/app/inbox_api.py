"""Caixa de aprovações: a fila e a decisão em um toque."""

from dataclasses import replace
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import StringConstraints

from . import inbox, routines, sends, watch
from .api import DB, CurrentUser, Decision, Payload, User, confirm, decide_approval, routine_call, watch_call
from .db import Connection

# Em spaces.PERSONAL: a fila é da pessoa e junta todos os espaços dela.
router = APIRouter(prefix="/api/approvals/inbox")

GONE = {"approved": "aprovado", "rejected": "recusado", "resolved": "resolvido", "dismissed": "descartado",
        "active": "aprovado", "cancelled": "recusado"}


@router.get("")
def list_inbox(conn: DB, user: CurrentUser, cursor: Annotated[str, Query(max_length=64)] = "") -> dict:
    with conn.transaction():
        items = inbox.pending(conn, user.company_id, user.id)
    start = next((index + 1 for index, item in enumerate(items) if item.id == cursor), 0)
    page = items[start:start + inbox.PAGE]
    more = start + inbox.PAGE < len(items)
    return {"total": len(items), "items": page, "next_cursor": page[-1].id if more else None}


@router.get("/sends")
def list_sends(conn: DB, user: CurrentUser, cursor: UUID | None = None) -> dict:
    """O que os bots enviaram a clientes: quem aprovou, o texto, para quem, quando e no que deu."""
    with conn.transaction():
        return sends.listing(conn, user.company_id, user.id, cursor)


class InboxDecision(Payload):
    decision: Literal["approve", "edit", "reject"]
    edited_body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)] | None = None


def taken(status: str, by: str | None) -> HTTPException:
    return HTTPException(409, f"Este pedido já foi {GONE.get(status, 'decidido')}{f' por {by}' if by else ''}.")


@router.post("/{item_id}/decision")
def decide_item(
    item_id: Annotated[str, StringConstraints(max_length=64)], payload: InboxDecision, conn: DB, user: CurrentUser,
) -> dict:
    if (payload.decision == "edit") != (payload.edited_body is not None):
        raise HTTPException(422, "Mande o texto novo para editar, e só nesse caso.")
    with conn.transaction():
        if item_id.startswith(inbox.ALERT):
            return decide_alert(conn, user, item_id.removeprefix(inbox.ALERT), payload)
        if item_id.startswith((inbox.ROUTINE, inbox.WATCH, inbox.RECHECK)):
            if payload.edited_body is not None:
                raise HTTPException(422, "Este pedido não tem texto para editar.")
            approved = payload.decision == "approve"
            return (decide_recheck if item_id.startswith(inbox.RECHECK) else decide_card)(conn, user, item_id, approved)
        if item_id.startswith(inbox.PRACTICE):
            return decide_practice(conn, user, item_id, payload)
        try:
            approval_id = UUID(item_id)
        except ValueError as exc:
            raise HTTPException(404, "Pedido não encontrado.") from exc
        # A trava decide quem chegou primeiro: o segundo toque lê o estado já mudado.
        row = conn.execute(
            f"""SELECT a.id, a.action, a.payload, a.message_id, a.status, c.user_id, c.bot_id, u.name AS decided_by
                FROM approvals a JOIN conversations c ON c.id = a.conversation_id
                LEFT JOIN users u ON u.id = a.decided_by
                WHERE a.id = %(id)s AND c.company_id = %(company)s AND {inbox.OWNERS}
                    AND a.message_id > c.cleared_through_message_id FOR UPDATE OF a""",
            {"id": approval_id, "company": user.company_id, "person": user.id},
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Pedido não encontrado.")
        if row["status"] != "pending":
            raise taken(row["status"], row["decided_by"])
        if payload.edited_body is not None:
            if inbox.draft_of(row["action"], row["payload"]) is None:
                raise HTTPException(422, "Este pedido não tem texto para editar.")
            if row["action"] == "browse_permission" and len(payload.edited_body) > inbox.TYPED_MAX:
                raise HTTPException(422, f"O texto pode ter até {inbox.TYPED_MAX} caracteres.")
            inbox.edit(conn, row, payload.edited_body, user.id)
        choice = Decision(decision="reject" if payload.decision == "reject" else "approve")
        # Age como o dono da conversa (a pessoa ou o espaço), pelo mesmo caminho do cartão.
        return decide_approval(approval_id, choice, conn, replace(user, id=row["user_id"], person_id=user.id))


def decide_alert(conn: Connection, user: User, event: str, payload: InboxDecision) -> dict:
    """Alerta de vigia: a pessoa copia o rascunho e responde. Aprovar só marca como resolvido."""
    row = conn.execute(
        f"""SELECT e.id, e.status, e.draft, c.user_id, c.bot_id
            FROM watch_events e JOIN watches w ON w.id = e.watch_id JOIN conversations c ON c.id = w.conversation_id
            WHERE e.id = %(id)s AND c.company_id = %(company)s AND {inbox.OWNERS} FOR UPDATE OF e""",
        {"id": int(event), "company": user.company_id, "person": user.id},
    ).fetchone() if event.isdecimal() and len(event) < 19 else None
    if row is None or row["status"] not in {"urgent", *GONE}:
        raise HTTPException(404, "Pedido não encontrado.")
    if row["status"] != "urgent":
        raise taken(row["status"], None)
    if payload.edited_body is not None and row["draft"] and payload.edited_body != row["draft"]:
        inbox.save_edit(conn, row["draft"], payload.edited_body, user.id, row["bot_id"], watch_event_id=row["id"])
        conn.execute("UPDATE watch_events SET draft = %s WHERE id = %s", (payload.edited_body, row["id"]))
    status = "dismissed" if payload.decision == "reject" else "resolved"
    watch_call(lambda: watch.resolve(conn, user.company_id, row["user_id"], row["id"], status))
    return {"id": f"{inbox.ALERT}{row['id']}", "status": status}


def decide_practice(conn: Connection, user: User, item_id: str, payload: InboxDecision) -> dict:
    from . import practice_api

    try:
        practice_id = UUID(item_id.removeprefix(inbox.PRACTICE))
    except ValueError as exc:
        raise HTTPException(404, "Pedido não encontrado.") from exc
    return practice_api.decide(conn, user, practice_id, payload.decision, payload.edited_body)


def decide_card(conn: Connection, user: User, item_id: str, approved: bool) -> dict:
    """Rotina ou vigia sugerido: liga ou recusa pelas mesmas funções do cartão no chat."""
    kind, _, number = item_id.partition("-")
    row = conn.execute(
        f"""SELECT m.id, m.payload->>'status' AS status, m.payload->>'source' AS source, c.user_id
            FROM messages m JOIN conversations c ON c.id = m.conversation_id
            WHERE m.id = %(id)s AND m.kind = %(kind)s AND c.company_id = %(company)s AND {inbox.OWNERS}
                AND m.id > c.cleared_through_message_id FOR UPDATE OF m""",
        {"id": int(number), "kind": "routine" if kind == "rotina" else "watch",
         "company": user.company_id, "person": user.id},
    ).fetchone() if number.isdecimal() and len(number) < 19 else None
    if row is None or row["status"] not in {"proposed", "active", "cancelled"}:
        raise HTTPException(404, "Pedido não encontrado.")
    if row["status"] != "proposed":
        raise taken(row["status"], None)
    owner = (conn, user.company_id, row["user_id"], row["id"])
    if kind == "rotina":
        routine_call(lambda: routines.confirm(*owner) if approved else routines.cancel(*owner))
    else:
        watch_call(lambda: watch.confirm(*owner) if approved else watch.cancel(*owner))
    # A chave do endereço de entrada só aparece uma vez: aqui ela não é mostrada, e em Vigias se gera outra.
    note = "Vigia ligado. Gere a chave de entrada na tela Vigias." if approved and row["source"] == "inbox" else None
    return {"id": item_id, "status": "approved" if approved else "rejected", "note": note}


def decide_recheck(conn: Connection, user: User, item_id: str, approved: bool) -> dict:
    try:
        proposal_id = UUID(item_id.removeprefix(inbox.RECHECK))
    except ValueError as exc:
        raise HTTPException(404, "Pedido não encontrado.") from exc
    row = conn.execute(
        f"""SELECT p.dismissed_at, c.user_id,
                   EXISTS (SELECT 1 FROM tasks t WHERE t.proposal_id = p.id) AS scheduled
            FROM proposals p JOIN conversations c ON c.id = p.conversation_id
            WHERE p.id = %(id)s AND c.company_id = %(company)s AND {inbox.OWNERS}
                AND p.message_id > c.cleared_through_message_id FOR UPDATE OF p""",
        {"id": proposal_id, "company": user.company_id, "person": user.id},
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Pedido não encontrado.")
    if row["scheduled"] or row["dismissed_at"]:
        raise taken("approved" if row["scheduled"] else "rejected", None)
    if approved:
        confirm(proposal_id, conn, replace(user, id=row["user_id"], person_id=user.id))
    else:
        conn.execute("UPDATE proposals SET dismissed_at = clock_timestamp() WHERE id = %s", (proposal_id,))
    return {"id": item_id, "status": "approved" if approved else "rejected"}
