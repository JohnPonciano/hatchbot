"""Espaços de trabalho: quem pode entrar e como a sessão age dentro deles.

Dentro de um espaço, `user.id` é o dono interno do espaço e `user.person_id` é a pessoa. Rota que
trata da conta da pessoa ou da empresa fica em PERSONAL. Rota esquecida falha fechada: ela procura
dados do dono do espaço e não encontra os da pessoa.
"""

import re
from dataclasses import replace
from typing import TYPE_CHECKING, Any
from uuid import UUID

from fastapi import HTTPException, Request

from . import trial
from .db import Connection

if TYPE_CHECKING:
    from .api import User

PERSONAL = (
    "/api/me/password", "/api/push", "/api/workspace", "/api/platform", "/api/spaces", "/api/credits",
    "/api/desktop", "/api/company/profile", "/api/company/profiles", "/api/company-access", "/api/impersonation",
    "/api/approvals/inbox", "/api/connections",
)
# Afetam todo mundo do espaço: só quem criou o espaço ou administra a empresa.
MANAGERS_ONLY = re.compile(
    r"POST /api/bots/[^/]+/(delete|autonomy|browser/reset)$|DELETE /api/bots/[^/]+/machine$")
CHANGED = "Você trocou de espaço em outra aba. Atualize a página."


def enter(conn: Connection, user: "User", session_hash: str) -> "User":
    """A identidade da sessão: a pessoa ou, com um espaço aberto, o dono do espaço.

    Confere a participação a cada requisição: quem sai do espaço perde o acesso na hora."""
    if user.company_access or user.impersonated_by:
        return user
    space = conn.execute(
        """SELECT t.id, t.owner_id, t.name, t.created_by
           FROM sessions s JOIN team_spaces t ON t.id = s.active_space_id
           JOIN team_space_members m ON m.space_id = t.id AND m.user_id = s.user_id
           WHERE s.token_hash = %s AND s.user_id = %s AND t.company_id = %s""",
        (session_hash, user.id, user.company_id),
    ).fetchone()
    if space is None:
        return user
    manages = user.role == "admin" or space["created_by"] == user.id
    return replace(
        user, id=space["owner_id"], person_id=user.id,
        space={"id": str(space["id"]), "name": space["name"], "can_manage": manages},
    )


def scoped(user: "User", request: Request) -> "User":
    """Identidade certa para a rota pedida."""
    trial.guard(user, request)
    path = request.url.path
    if any(path == item or path.startswith(item + "/") for item in PERSONAL):
        return replace(user, id=user.person_id, person_id=None, space=None) if user.person_id else user
    shown = request.headers.get("x-dot-space")
    if shown is not None and path != "/api/me" and shown != (user.space["id"] if user.space else ""):
        raise HTTPException(409, CHANGED)
    if user.space and not user.space["can_manage"] and MANAGERS_ONLY.match(f"{request.method} {path}"):
        raise HTTPException(403, "Só quem administra este espaço pode fazer isso.")
    return user


def free_name(conn: Connection, company_id: UUID, owner_id: UUID, name: str) -> str:
    """Lia, Lia 2, Lia 3: o nome é único por dono."""
    taken = {row["name"].casefold() for row in conn.execute(
        "SELECT name FROM bots WHERE company_id = %s AND user_id = %s", (company_id, owner_id),
    ).fetchall()}
    candidate, number = name, 2
    while candidate.casefold() in taken:
        candidate = f"{name[:44]} {number}"
        number += 1
    return candidate


def move_bot(conn: Connection, bot: dict[str, Any], owner_id: UUID) -> None:
    """Troca o dono do bot e do que é dele. O que é da pessoa (contas, permissões) não vai junto."""
    company_id, old = bot["company_id"], bot["user_id"]
    chat = conn.execute(
        """SELECT id, COALESCE(busy_since > clock_timestamp() - interval '5 minutes', false)
                  OR EXISTS (SELECT 1 FROM agent_jobs j WHERE j.state <> 'finished'
                             AND (j.conversation_id = c.id OR j.bot_id = c.bot_id)) AS busy
           FROM conversations c WHERE company_id = %s AND user_id = %s AND bot_id = %s FOR UPDATE""",
        (company_id, old, bot["id"]),
    ).fetchone()
    if chat and chat["busy"]:
        raise HTTPException(409, f"{bot['name']} está trabalhando. Espere terminar ou pare a tarefa antes de mover.")
    # Autonomia volta a pedir: ela foi dada quando só uma pessoa mandava neste bot.
    conn.execute(
        "UPDATE bots SET user_id = %s, name = %s, autonomy = 'ask', pinned_at = NULL, computer_enabled = false WHERE id = %s",
        (owner_id, free_name(conn, company_id, owner_id, bot["name"]), bot["id"]),
    )
    for table in ("google_bot_access", "approval_rules", "bot_mcp_servers", "browser_run_routes", "site_logins"):
        conn.execute(f"DELETE FROM {table} WHERE bot_id = %s", (bot["id"],))
    # A meta que o bot confere segue com ele, junto da rotina.
    conn.execute("UPDATE goals SET user_id = %s WHERE bot_id = %s", (owner_id, bot["id"]))
    conn.execute("UPDATE bot_systems SET user_id = %s WHERE bot_id = %s", (owner_id, bot["id"]))
    if chat:
        conn.execute(
            """UPDATE approvals SET status = 'rejected', decided_at = clock_timestamp()
               WHERE conversation_id = %s AND status = 'pending'""",
            (chat["id"],),
        )
        conn.execute(
            """UPDATE attachments a SET user_id = %s
               WHERE a.company_id = %s AND a.user_id = %s AND EXISTS (
                   SELECT 1 FROM messages m WHERE m.conversation_id = %s
                       AND m.payload::text LIKE '%%' || a.id::text || '%%')""",
            (owner_id, company_id, old, chat["id"]),
        )
        # A tarefa aponta para conversa e dono juntos: a conferência espera as duas trocas.
        conn.execute("SET CONSTRAINTS tasks_company_id_user_id_conversation_id_fkey DEFERRED")
        conn.execute("UPDATE conversations SET user_id = %s WHERE id = %s", (owner_id, chat["id"]))
        conn.execute("UPDATE tasks SET user_id = %s WHERE conversation_id = %s", (owner_id, chat["id"]))
        conn.execute("SET CONSTRAINTS tasks_company_id_user_id_conversation_id_fkey IMMEDIATE")
