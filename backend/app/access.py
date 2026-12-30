"""O bot pede no chat o que falta, e a tarefa continua de onde parou depois do toque da pessoa.

Dois pedidos usam o mesmo cartão:

- `access_request`: falta uma conta Google, uma ferramenta do catálogo ou um servidor MCP. O turno fica
  guardado na aprovação e volta para a fila com o resultado pronto, sem passar pelo navegador.
- `browse_permission`: o navegador parou antes de uma ação externa ou num login. A navegação volta
  com as páginas, anotações e créditos já gastos.

Só a pessoa libera, sempre pelo cartão. "Só nesta tarefa" não liga a autonomia do bot e ainda
pergunta antes de pagar ou apagar. Num app de mensagem, a liberação cobre só o texto ou o passo do
cartão (`send_guard`).
"""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from . import followups, google_plugins, mcp_catalog
from .actions import post
from .db import Connection
from .enterprise import audit
from .integrations import IntegrationOwner
from .providers import ChatContext, ToolResult, ToolSpec
from .turns import ChatTurn

SERVER = "ZaiZai"
TOOL = "pedir_acesso"
ACTIONS = ("access_request", "browse_permission")
MCP_PREFIX = "mcp:"
PRODUCT_NAMES = {
    "gmail": "Gmail", "agenda": "Google Agenda", "drive": "Google Drive", "docs": "Google Docs",
    "sheets": "Google Sheets", "slides": "Google Slides", "tasks": "Google Tarefas",
}


class NeedsConnection(Exception):
    """O serviço ainda não foi conectado: a tela abre o login dele e volta para o cartão."""

    def __init__(self, product: str) -> None:
        super().__init__(product)
        self.product = product


class AccessError(Exception):
    pass


def turn_payload(
    context: ChatContext, steps: int, attachment_ids: Sequence[object], chat_turn: ChatTurn | None,
) -> dict[str, Any]:
    """O que `jobs.resume_browse` precisa para continuar o turno do chat depois."""
    return {
        "turn": context.model_dump(
            mode="json", exclude={"bot", "tools", "dev_repo", "memories", "attachments", "related_chats"},
        ),
        "steps": steps,
        "request_message_id": chat_turn.message_id if chat_turn is not None else None,
        "think": context.think,
        "tier": context.tier,
        "attachment_ids": [str(attachment_id) for attachment_id in attachment_ids],
    }


def missing(conn: Connection, owner: IntegrationOwner, bot_id: UUID) -> dict[str, str]:
    """Serviços que este bot ainda não usa e que a pessoa pode liberar com um toque: id -> nome."""
    with conn.transaction():
        found: dict[str, str] = {}
        if google_plugins.configuration() is not None:
            status = google_plugins.status(conn, owner.company_id, owner.user_id)
            allowed = set(status["bot_products"].get(str(bot_id), []))
            found = {product: name for product, name in PRODUCT_NAMES.items()
                     if product not in allowed or not status["products"][product]}
        servers = conn.execute(
            """SELECT s.id, s.name FROM mcp_servers s
               WHERE s.company_id = %s AND s.user_id = %s AND NOT EXISTS (
                   SELECT 1 FROM bot_mcp_servers b WHERE b.server_id = s.id AND b.bot_id = %s)
               ORDER BY lower(s.name)""",
            (owner.company_id, owner.user_id, bot_id),
        ).fetchall()
        apps = mcp_catalog.suggestions(conn, owner)
    return found | {f"{MCP_PREFIX}{row['id']}": row["name"] for row in servers} | apps


def specs(conn: Connection, owner: IntegrationOwner, bot_id: UUID | None) -> list[ToolSpec]:
    services = missing(conn, owner, bot_id) if bot_id is not None else {}
    if not services:
        return []
    names = "; ".join(f"{service} = {name}" for service, name in services.items())
    return [ToolSpec(
        server=SERVER, name=TOOL, read_only=False,
        description=(
            "Mostra um botão no chat para a pessoa liberar um serviço que o pedido exige e que você "
            "ainda não tem. Depois do toque dela você continua o pedido sozinho. Use em vez de mandar "
            "a pessoa abrir as configurações, e só quando o pedido depende mesmo do serviço. "
            f"Serviços: {names}."
        ),
        input_schema={"type": "object", "properties": {
            "service": {"type": "string", "enum": list(services)},
            "why": {"type": "string", "minLength": 1, "maxLength": 300},
        }, "required": ["service", "why"], "additionalProperties": False},
    )]


def ask(conn: Connection, conversation_id: UUID, action: str, text: str, card: dict[str, Any],
        resume: dict[str, Any]) -> UUID:
    """O cartão leva só o que a pessoa vê; o trabalho parado fica na aprovação."""
    card = {"action": action, "status": "review", **card}
    message_id = post(conn, conversation_id, text, card["bot_name"], "approval", card)
    row = conn.execute(
        "INSERT INTO approvals (conversation_id, message_id, action, payload) VALUES (%s, %s, %s, %s) RETURNING id",
        (conversation_id, message_id, action, Jsonb({**card, "resume": resume})),
    ).fetchone()
    assert row is not None
    return row["id"]


def ask_service(
    conn: Connection, owner: IntegrationOwner, chat_turn: ChatTurn, bot_id: UUID, bot_name: str,
    arguments: dict[str, Any], context: ChatContext, steps: int, *, lock_turn: bool = True,
) -> bool:
    """Posta o cartão do serviço. False quando o serviço pedido não está entre os que faltam."""
    service = str(arguments.get("service") or "")
    name = missing(conn, owner, bot_id).get(service)
    if name is None:
        return False
    with conn.transaction():
        chat_turn.ensure(conn, lock=lock_turn)
        sent = conn.execute(
            "SELECT payload->'attachments' AS files FROM messages WHERE id = %s AND conversation_id = %s",
            (chat_turn.message_id, chat_turn.conversation_id),
        ).fetchone()
        files = [item["id"] for item in (sent["files"] if sent else None) or []]
        ask(conn, chat_turn.conversation_id, "access_request", f"Preciso do {name} para continuar.", {
            "bot_id": str(bot_id), "bot_name": bot_name, "service": service, "service_name": name,
            "why": str(arguments.get("why") or "")[:300], "token_help": mcp_catalog.token_help(service),
        }, turn_payload(context, steps, files, chat_turn))
    return True


def ask_browser(
    conn: Connection, conversation_id: UUID, bot_id: UUID, bot_name: str, goal: str, job_id: int,
    request: dict[str, Any], checkpoint: dict[str, Any],
) -> None:
    """Guarda a navegação parada na própria aprovação. Roda na transação que fecha o job."""
    row = conn.execute("SELECT payload FROM agent_jobs WHERE id = %s", (job_id,)).fetchone()
    data = {key: value for key, value in ((row and row["payload"]) or {}).items() if key != "result"}
    texts = {
        "login": f"O login de {request['site']} não funcionou. Confira os dados." if request.get("retry")
        else f"Entre na sua conta em {request['site']} para eu continuar.",
        "confirm": "Esta ação pode não ter volta. Confirma?",
        "permission": f"Posso continuar em {request['site']}?",
    }
    ask(conn, conversation_id, "browse_permission", texts[request["need"]], {
        "bot_id": str(bot_id), "bot_name": bot_name, "goal": goal,
        **{key: request.get(key) for key in ("need", "site", "step", "draft", "form", "retry", "single")},
        **({"followup": data["followup"]} if data.get("followup") else {}),
    }, {**data, "browse_checkpoint": checkpoint, "confirm": request.get("confirm"), "field": request.get("field")})


def grants(data: dict[str, Any]) -> dict[str, Any]:
    """O que a pessoa liberou só para esta navegação, no formato de `agent.AgentJob`."""
    return {"allowed": data.get("allowed") is True, "confirmed": data.get("confirmed"),
            "approved_text": data.get("approved_text"), "approved_step": data.get("approved_step")}


def _continue_message(conn: Connection, conversation_id: UUID, text: str) -> int:
    """A resposta entra como mensagem da pessoa: registra a escolha e vale como novo turno, que o
    botão Parar cancela. O turno antigo pode já ter sido cancelado por outra mensagem."""
    row = conn.execute(
        "INSERT INTO messages (conversation_id, role, content) VALUES (%s, 'user', %s) RETURNING id",
        (conversation_id, text),
    ).fetchone()
    assert row is not None
    return row["id"]


def change_card(conn: Connection, approval: dict[str, Any], **changes: Any) -> None:
    """O cartão continua aberto, com outra etapa: senha recusada, código do SMS."""
    from .jobs import update_card

    conn.execute("UPDATE approvals SET payload = payload || %s WHERE id = %s", (Jsonb(changes), approval["id"]))
    update_card(conn, approval["message_id"], "review", **changes)


def close_card(conn: Connection, approval: dict[str, Any], approved: bool, **changes: Any) -> None:
    _set_card(conn, approval, approved, **changes)


def _set_card(conn: Connection, approval: dict[str, Any], approved: bool, **changes: Any) -> None:
    from .jobs import update_card

    status = "approved" if approved else "rejected"
    # O turno guardado sai da aprovação: ele já foi para a fila ou não serve mais.
    conn.execute(
        """UPDATE approvals SET status = %s, decided_at = clock_timestamp(), payload = payload - 'resume'
           WHERE id = %s""",
        (status, approval["id"]),
    )
    update_card(conn, approval["message_id"], status, **changes)


def _link(conn: Connection, owner: IntegrationOwner, bot_id: UUID, service: str) -> None:
    """Liga o serviço ao bot. O banco confere de novo o dono do servidor e a conta conectada."""
    if service.startswith(MCP_PREFIX):
        linked = conn.execute(
            """INSERT INTO bot_mcp_servers (bot_id, server_id)
               SELECT %s, id FROM mcp_servers WHERE id = %s AND company_id = %s AND user_id = %s
               ON CONFLICT (bot_id, server_id) DO UPDATE SET server_id = EXCLUDED.server_id
               RETURNING server_id""",
            (bot_id, UUID(service.removeprefix(MCP_PREFIX)), owner.company_id, owner.user_id),
        ).fetchone()
        if linked is None:
            raise AccessError("Este servidor MCP foi removido.")
        return
    if service.startswith(mcp_catalog.PREFIX):
        if not mcp_catalog.link(conn, owner, service.removeprefix(mcp_catalog.PREFIX), bot_id, True):
            raise NeedsConnection(service)
        return
    if not google_plugins.status(conn, owner.company_id, owner.user_id)["products"].get(service):
        raise NeedsConnection(service)
    google_plugins.allow(conn, owner.company_id, owner.user_id, bot_id, service)


def decide(
    conn: Connection, owner: IntegrationOwner, approval: dict[str, Any], approved: bool, scope: str,
    allow_external_ai: bool, *, saved_login: bool = False,
) -> str:
    """Aplica a escolha e devolve o trabalho para a fila. Roda na transação de quem trancou a
    aprovação; levanta sem mudar nada quando ainda falta conectar a conta."""
    data = approval["payload"]
    conversation_id = approval["conversation_id"]
    if data.get("manual"):
        # Login pedido pela página que a pessoa abriu: não há tarefa parada para continuar.
        _set_card(conn, approval, approved)
        return "approved" if approved else "rejected"
    if not approved:
        _set_card(conn, approval, False)
        if data.get("followup"):
            followups.finish(conn, UUID(data["followup"]), "stopped", "Você não autorizou")
            post(conn, conversation_id, "Combinado, não envio e parei este acompanhamento.", data["bot_name"])
            return "rejected"
        post(conn, conversation_id, f"Combinado, sigo sem o {data['service_name']}."
             if approval["action"] == "access_request" else "Combinado, parei por aqui no navegador.",
             data["bot_name"])
        return "rejected"
    bot_id = UUID(data["bot_id"])
    bot = conn.execute(
        "SELECT name FROM bots WHERE id = %s AND company_id = %s AND user_id = %s FOR UPDATE",
        (bot_id, owner.company_id, owner.user_id),
    ).fetchone()
    if bot is None:
        raise AccessError("O bot que fez este pedido foi excluído.")
    if approval["action"] == "access_request":
        _approve_service(conn, owner, approval, bot_id, bot["name"], allow_external_ai)
    else:
        _approve_browser(conn, owner, approval, bot_id, bot["name"], scope, saved_login)
    return "approved"


def _approve_service(
    conn: Connection, owner: IntegrationOwner, approval: dict[str, Any], bot_id: UUID, bot_name: str,
    allow_external_ai: bool,
) -> None:
    from .jobs import enqueue

    if not allow_external_ai:
        raise AccessError("Integrações externas estão desativadas neste workspace.")
    data = approval["payload"]
    name = data["service_name"]
    _link(conn, owner, bot_id, data["service"])
    audit(conn, owner.company_id, owner.user_id, "bot.access_granted", f"{bot_name} · {name}")
    _set_card(conn, approval, True)
    if not data["resume"]:
        # Pedido da configuração inicial: não há tarefa parada para continuar.
        post(conn, approval["conversation_id"], f"Pronto, já consigo usar o {name}.", bot_name)
        return
    message_id = _continue_message(conn, approval["conversation_id"], f"Liberei o {name}. Pode continuar.")
    result = ToolResult(
        server=SERVER, tool=TOOL, arguments={"service": data["service"]},
        result=f"A pessoa liberou o {name}. As ferramentas dele já estão disponíveis: "
               "continue o pedido original agora.",
    )
    enqueue(conn, approval["conversation_id"], approval["message_id"], bot_id, bot_name, "browse",
            f"Continuar com {name}", payload={
                **data["resume"], "request_message_id": message_id, "result": result.model_dump(mode="json"),
            })


def _approve_browser(
    conn: Connection, owner: IntegrationOwner, approval: dict[str, Any], bot_id: UUID, bot_name: str,
    scope: str, saved_login: bool = False,
) -> None:
    from . import sends, whatsapp
    from .jobs import enqueue

    data = approval["payload"]
    resume = dict(data["resume"])
    # Cada confirmação vale para uma ação: a anterior não segue junto.
    resume["confirmed"] = resume.pop("confirm", None)
    need = data["need"]
    resume["approved_step"] = data.get("step")
    # O texto aprovado vai palavra por palavra: a IA não escreve outro na hora de digitar.
    field = resume.pop("field", None)
    resume["approved_text"] = {"text": data["draft"], "field": field} if data.get("draft") else None
    if need == "permission" and resume["approved_text"] and str(field).startswith(whatsapp.FIELD):
        sends.queue(conn, owner, approval, bot_id, bot_name, str(field)[len(whatsapp.FIELD):], data["draft"])
    # Confirmar uma ação sem volta nunca vira permissão permanente.
    always = need == "permission" and scope == "bot"
    if always:
        conn.execute("UPDATE bots SET autonomy = 'notify' WHERE id = %s", (bot_id,))
        audit(conn, owner.company_id, owner.user_id, "bot.autonomy_enabled", bot_name)
    elif need != "login":
        resume["allowed"] = True
        audit(conn, owner.company_id, owner.user_id, "bot.action_allowed",
              f"{bot_name} · {data['site']} · {data.get('step') or ''}"[:300])
    _set_card(conn, approval, True, **({"scope": "bot"} if always else {}))
    text = {"login": "Preenchi o login. Pode continuar." if saved_login else "Já entrei. Pode continuar.", "confirm": "Confirmo. Pode continuar."}.get(
        need, "Pode continuar, e sempre que precisar." if always
        else "Pode fazer isso." if data.get("single") else "Pode continuar nesta tarefa.")
    resume["request_message_id"] = _continue_message(conn, approval["conversation_id"], text)
    card_id = post(conn, approval["conversation_id"], f"Continuando no navegador: {data['goal']}", bot_name,
                   "browse", {
                       "bot_id": str(bot_id), "bot_name": bot_name, "goal": data["goal"], "status": "queued",
                       "step": "Voltando ao navegador…", "steps": resume["browse_checkpoint"]["steps"],
                   })
    enqueue(conn, approval["conversation_id"], card_id, bot_id, bot_name, "browse", data["goal"],
            payload=resume)


def find(conn: Connection, owner: IntegrationOwner, approval_id: UUID) -> dict[str, Any] | None:
    """O pedido de serviço ainda aberto desta pessoa, trancado para decidir."""
    return conn.execute(
        """SELECT a.id, a.status, a.payload, a.conversation_id, a.action, a.message_id, c.bot_id
           FROM approvals a JOIN conversations c ON c.id = a.conversation_id
           WHERE a.id = %s AND c.company_id = %s AND c.user_id = %s AND a.status = 'pending'
               AND a.action = 'access_request' AND a.message_id > c.cleared_through_message_id
           FOR UPDATE OF a""",
        (approval_id, owner.company_id, owner.user_id),
    ).fetchone()


def connected(conn: Connection, owner: IntegrationOwner, approval_id: UUID) -> str | None:
    """Volta do login do Google: libera o serviço do cartão e diz para qual conversa voltar."""
    with conn.transaction():
        approval = find(conn, owner, approval_id)
        if approval is None:
            return None
        try:
            decide(conn, owner, approval, True, "once", True)
        except NeedsConnection:
            name = approval["payload"]["service_name"]
            post(conn, approval["conversation_id"],
                 f"Não consegui acesso ao {name}. Toque em Conectar de novo e aceite as permissões.",
                 approval["payload"]["bot_name"])
        except AccessError as exc:
            post(conn, approval["conversation_id"], str(exc), approval["payload"]["bot_name"])
    return f"/?bot={approval['bot_id']}" if approval["bot_id"] else "/"
