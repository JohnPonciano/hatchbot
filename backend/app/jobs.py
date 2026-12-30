"""Trabalho aprovado no chat, executado de forma persistente fora do processo da API."""

import logging
import os
import time
from collections.abc import Callable, Sequence
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from threading import Event
from typing import Any
from functools import partial
from uuid import UUID

from psycopg import Error
from psycopg.types.json import Jsonb

from . import access, agent, approval_rules, attachments, autonomy, bot_skills, browser, chat_history, credits, desktop, enterprise, goals, google_plugins, google_workspace, heartbeat, initiator, manifest, mcp, mcp_catalog, memory, python_sandbox, routines, shutdown, trace, trial, usage, workstation
from .actions import post
from .auth import demo_mode
from .chat import TaskBrowse, TaskDelivery, ToolHooks, memory_hooks, run_turn
from .db import Connection, close_leftover_transaction, connect
from .integrations import IntegrationOwner, active_integration, workspace_provider
from .providers import (
    BotProfile, Browse, ChatContext, ChatMessage, Delegate, Develop, InstallMcp, LLMProvider,
    ProviderError, Reply, ToolResult, ToolSpec, UseTool,
)
from .turns import ChatTurn, TurnCancelled

logger = logging.getLogger(__name__)
BOT_JOB_LOCK = 27183


CONTEXT_LIMIT = 4000
CONTEXT_MESSAGES = 8
RESULT_LIMIT = 7000  # cabe a resposta inteira das ferramentas: a tela a mostra em lista ou tabela


def conversation_context(conn: Connection, conversation_id: UUID) -> list[dict[str, Any]]:
    """Foto recente da conversa de origem, para a tarefa delegada ser autossuficiente.

    Sem isto, o bot delegado começava do zero e respondia que não tinha o conteúdo referenciado
    ("o resumo acima") — a delegação morria na largada ao vivo.
    """
    rows = conn.execute(
        """SELECT role, bot_name, content FROM messages
           WHERE conversation_id = %s AND kind = 'text' AND role IN ('user', 'assistant')
           ORDER BY id DESC LIMIT %s""",
        (conversation_id, CONTEXT_MESSAGES),
    ).fetchall()
    context: list[dict[str, Any]] = []
    total = 0
    for row in reversed(rows):
        content = str(row["content"])[:1200]
        if total + len(content) > CONTEXT_LIMIT:
            break
        total += len(content)
        context.append({
            "role": row["role"],
            "bot_name": row["bot_name"],
            "content": content,
        })
    return context


def propose(
    conn: Connection, conversation_id: UUID, bot_id: UUID, target: str, task: str, sender: str
) -> int:
    payload = {
        "action": "delegate",
        "bot_id": str(bot_id),
        "bot_name": target,
        "task": task,
        "status": "review",
        "context": conversation_context(conn, conversation_id),
    }
    card_id = post(conn, conversation_id, f"Delegar para {target}", sender, "approval", payload)
    conn.execute(
        """INSERT INTO approvals (conversation_id, message_id, action, payload)
           VALUES (%s, %s, 'delegate', %s)""",
        (conversation_id, card_id, Jsonb(payload)),
    )
    return card_id


def enqueue(
    conn: Connection, conversation_id: UUID, card_id: int, bot_id: UUID, bot_name: str,
    kind: str, goal: str, start_url: str | None = None, payload: dict | None = None,
) -> None:
    conn.execute(
        """INSERT INTO agent_jobs (conversation_id, card_id, bot_id, bot_name, kind, goal, start_url,
               payload)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
        (conversation_id, card_id, bot_id, bot_name, kind, goal, start_url,
         Jsonb(payload) if payload is not None else None),
    )


def update_card(conn: Connection, card_id: int, status: str, **payload: Any) -> None:
    conn.execute(
        """WITH updated AS (
               UPDATE messages SET payload = payload || %s
               WHERE id = %s RETURNING conversation_id, kind
           )
           SELECT pg_notify('dot_events', json_build_object(
               'type', 'message', 'user_id', c.user_id, 'bot_id', c.bot_id, 'kind', updated.kind
           )::text) FROM updated JOIN conversations c ON c.id = updated.conversation_id""",
        (Jsonb({"status": status, **payload}), card_id),
    )


def queue_browse(
    conn: Connection, meter: credits.Meter, conversation_id: UUID, card_id: int, bot_id: UUID,
    bot: BotProfile, decision: Browse, context: ChatContext, steps: int,
    attachment_ids: Sequence[UUID], *, chat_turn: ChatTurn | None = None,
    read_only: bool = False,
) -> None:
    try:
        meter.admit_agent(bot.model_tier, bot_id)
    except credits.LimitReached as exc:
        update_card(conn, card_id, "error", step=None)
        post(conn, conversation_id, str(exc), bot.name)
        return
    update_card(conn, card_id, "queued", bot_id=str(bot_id))
    payload = {
        **access.turn_payload(context, steps, attachment_ids, chat_turn),
        "capture_page": agent.wants_screenshot(context.message) and not any(
            result.server == "ZaiZai" and result.tool == "browse" and result.arguments.get("screenshot")
            for result in context.tool_results
        ),
        **({"read_only": True} if read_only else {}),
    }
    enqueue(conn, conversation_id, card_id, bot_id, bot.name, "browse", decision.goal, decision.url, payload)


def cancel_chat_jobs(conn: Connection, conversation_id: UUID) -> list[tuple[UUID, int]]:
    running = conn.execute(
        """SELECT bot_id, id FROM agent_jobs WHERE conversation_id = %s
           AND kind = 'browse' AND state = 'running' AND bot_id IS NOT NULL""",
        (conversation_id,),
    ).fetchall()
    jobs = conn.execute(
        """UPDATE agent_jobs SET state = 'finished', payload = NULL
           WHERE conversation_id = %s AND kind = 'browse' AND state <> 'finished' RETURNING card_id""",
        (conversation_id,),
    ).fetchall()
    for job in jobs:
        update_card(conn, job["card_id"], "stopped", step=None)
    tool_cards = conn.execute(
        """SELECT id FROM messages WHERE conversation_id = %s AND kind = 'mcp'
           AND payload->>'status' = 'running' AND payload->>'read_only' = 'true'""",
        (conversation_id,),
    ).fetchall()
    for card in tool_cards:
        update_card(conn, card["id"], "error", result="Pesquisa interrompida.")
    return [(row["bot_id"], row["id"]) for row in running]


def browse_chat_turn(conn: Connection, job: dict) -> ChatTurn | None:
    if job["kind"] != "browse":
        return None
    data = job["payload"] or {}
    message_id = data.get("request_message_id")
    if message_id is None:
        # Trabalhos enfileirados antes da atualização não contêm o ID da mensagem original.
        with conn.transaction():
            row = conn.execute(
                """SELECT MAX(id) AS id FROM messages WHERE conversation_id = %s
                   AND role = 'user' AND id < %s""",
                (job["conversation_id"], job["card_id"]),
            ).fetchone()
        message_id = row["id"] if row else None
    return ChatTurn(job["conversation_id"], message_id) if message_id is not None else None


SEARCH_SERVER = "ZaiZai"
# A partir daqui, o resto das ferramentas MCP espera atrás de search_tools: modelo
# escolhe bem entre poucas opções; com dezenas na lista, erra o nome e o servidor.
VISIBLE_MCP_LIMIT = 8
SEARCH_LIMIT = 8


def search_tools_spec() -> ToolSpec:
    return ToolSpec(
        server=SEARCH_SERVER, name="search_tools", read_only=True,
        description="Procura entre as outras ferramentas MCP deste bot que não estão na lista. "
                    "Use com query (palavras do que você procura) e chame as encontradas pelos nomes reais.",
        input_schema={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    )


def split_mcp_tools(specs: Sequence[ToolSpec]) -> tuple[list[ToolSpec], list[ToolSpec]]:
    """(visíveis no prompt, adormecidas atrás de search_tools) a partir do limite."""
    ordered = list(specs)
    if len(ordered) <= VISIBLE_MCP_LIMIT:
        return ordered, []
    return ordered[:VISIBLE_MCP_LIMIT], ordered[VISIBLE_MCP_LIMIT:]


def _fold(text: str) -> str:
    import unicodedata

    folded = unicodedata.normalize("NFD", text.casefold())
    return "".join(c for c in folded if not unicodedata.combining(c))


def search_specs(deferred: Sequence[ToolSpec], query: str, limit: int = SEARCH_LIMIT) -> list[ToolSpec]:
    """Casa por palavras no servidor/nome/descrição; sem casar, devolve as primeiras."""
    words = [word for word in _fold(query).split() if len(word) >= 3]
    if not words:
        return list(deferred[:limit])
    scored = []
    for index, spec in enumerate(deferred):
        haystack = _fold(f"{spec.server} {spec.name} {spec.description}")
        score = sum(1 for word in words if word in haystack)
        if score:
            scored.append((-score, index, spec))
    scored.sort(key=lambda item: (item[0], item[1]))
    return [spec for _, _, spec in scored[:limit]]


def describe_specs(specs: Sequence[ToolSpec]) -> str:
    lines = []
    for spec in specs:
        props = spec.input_schema.get("properties") if isinstance(spec.input_schema, dict) else None
        args = ", ".join(props) if isinstance(props, dict) and props else "sem argumentos declarados"
        lines.append(
            f'- server="{spec.server}" tool="{spec.name}" read_only={spec.read_only} '
            f"argumentos: {args} — {spec.description[:200]}"
        )
    return "\n".join(lines)


def chat_tools(
    conn: Connection, owner: IntegrationOwner, allow_external_ai: bool,
    conversation_id: UUID, bot_ids: dict[int, UUID], *, chat_turn: ChatTurn | None = None,
    lock_turn: bool = True,
) -> ToolHooks:
    """Ferramentas MCP de cada bot no turno: leitura roda já; o resto vira pedido de aprovação."""
    loaded: dict[UUID, mcp.BotTools] = {}

    def of(bot: BotProfile | None) -> mcp.BotTools | None:
        bot_id = bot_ids.get(id(bot)) if bot is not None else None
        if bot_id is None:
            return None
        if bot_id not in loaded:
            with conn.transaction():
                loaded[bot_id] = mcp.tools_for_bot(conn, owner, bot_id, allow_external_ai)
        return loaded[bot_id]

    def lists(bot: BotProfile | None) -> tuple[list[ToolSpec], list[ToolSpec]]:
        """(no prompt, atrás de search_tools). Docs/Sheets/Slides/Tarefas do Google esperam
        na busca: são muitas e só entram quando o pedido é sobre elas."""
        tools = of(bot)
        bot_id = bot_ids.get(id(bot)) if bot is not None else None
        personal = (google_plugins.specs(conn, owner.company_id, owner.user_id, bot_id)
                    if allow_external_ai and bot_id is not None else [])
        workspace = [spec for spec in personal if spec.name in google_workspace.TOOLS]
        core = [spec for spec in personal if spec.name not in google_workspace.TOOLS]
        computer_specs = (desktop.specs_for_owner(owner.user_id, bot_id)
                          if allow_external_ai and bot_id is not None else [])
        visible, deferred = split_mcp_tools(tools.specs if tools else [])
        return visible + core + computer_specs, deferred + workspace

    goal_tools = goals.ChatGoals(conn, owner, conversation_id, chat_turn, lock_turn)

    def specs(bot: BotProfile | None) -> list[ToolSpec]:
        offered, deferred = lists(bot)
        offered.extend(goal_tools.specs())
        if deferred:
            offered.append(search_tools_spec())
        if allow_external_ai and chat_turn is not None and bot is not None:
            offered.extend(access.specs(conn, owner, bot_ids.get(id(bot))))
        return offered

    def ask_access(bot: BotProfile, decision: UseTool, bot_name: str, context: ChatContext, steps: int) -> bool:
        return chat_turn is not None and access.ask_service(
            conn, owner, chat_turn, bot_ids[id(bot)], bot_name, decision.arguments, context, steps,
            lock_turn=lock_turn)

    def run(bot: BotProfile | None, decision: UseTool, bot_name: str) -> ToolResult | None:
        bot_id = bot_ids.get(id(bot)) if bot is not None else None
        if decision.server == SEARCH_SERVER and decision.tool == "search_tools":
            deferred = lists(bot)[1]
            found = search_specs(deferred, str(decision.arguments.get("query") or ""))
            text = describe_specs(found) if found else (
                "Nenhuma ferramenta encontrada para essa busca. Tente palavras do nome "
                "ou da descrição (ex.: nota, planilha, mensagem)."
            )
            return ToolResult(server=SEARCH_SERVER, tool="search_tools",
                              arguments=decision.arguments, result=text)
        if decision.server == goals.SERVER and decision.tool in goals.TOOLS:
            return goal_tools.run(bot_id, bot_name, decision)
        if decision.server == google_plugins.SERVER:
            if bot_id is None or not allow_external_ai:
                return ToolResult(server=decision.server, tool=decision.tool,
                                  arguments=decision.arguments, error=True, result="Plugin não autorizado.")
            available = {spec.name for spec in google_plugins.specs(
                conn, owner.company_id, owner.user_id, bot_id)}
            if decision.tool not in available:
                return ToolResult(server=decision.server, tool=decision.tool,
                                  arguments=decision.arguments, error=True,
                                  result="Essa ferramenta Google não está ligada para este bot.")
            if decision.tool in google_plugins.WRITE_TOOLS:
                # Regra salva pela pessoa (nesta conversa ou sempre para este agente):
                # roda direto, com o cartão mostrando que foi a regra dela que permitiu.
                free = autonomy.free_call(conn, owner.company_id, owner.user_id, bot_id, decision.tool, decision.arguments)
                allowed_by = free or approval_rules.allowed(
                    conn, owner.company_id, owner.user_id, bot_id, conversation_id,
                    google_plugins.SERVER, decision.tool, decision.arguments,
                )
                if allowed_by:
                    payload = {
                        "server": google_plugins.SERVER, "tool": decision.tool,
                        "arguments": decision.arguments, "why": decision.why, "bot_name": bot_name,
                        "bot_id": str(bot_id), "action": "google_call", "status": "running",
                        "read_only": False, "allowed_by": allowed_by,
                    }
                    with conn.transaction():
                        if chat_turn is not None:
                            chat_turn.ensure(conn, lock=lock_turn)
                        card_id = post(conn, conversation_id, f"Usando {decision.tool}", bot_name,
                                       "mcp", payload)
                    result = google_plugins.run(conn, owner.company_id, owner.user_id, bot_id,
                                                decision.tool, decision.arguments)
                    with conn.transaction():
                        if chat_turn is not None:
                            chat_turn.ensure(conn, lock=lock_turn)
                        update_card(conn, card_id, "error" if result.error else "done",
                                    result=result.result[:RESULT_LIMIT])
                    return result
                # Alteração no Google: só roda depois que a pessoa aprovar no cartão.
                with conn.transaction():
                    if chat_turn is not None:
                        chat_turn.ensure(conn, lock=lock_turn)
                    payload = {
                        "server": google_plugins.SERVER, "tool": decision.tool,
                        "arguments": decision.arguments, "why": decision.why, "bot_name": bot_name,
                        "bot_id": str(bot_id), "action": "google_call", "status": "review",
                        "read_only": False,
                    }
                    card_id = post(conn, conversation_id, f"Usar {decision.tool}", bot_name,
                                   "approval", payload)
                    conn.execute(
                        """INSERT INTO approvals (conversation_id, message_id, action, payload)
                           VALUES (%s, %s, 'google_call', %s)""",
                        (conversation_id, card_id, Jsonb(payload)),
                    )
                desktop.notify_owner_sync(owner.user_id, {
                    "title": f"{bot_name} pede sua aprovação",
                    "body": f"{decision.tool} (Google)",
                    "url": f"/?bot={bot_id}",
                })
                return None
            with conn.transaction():
                if chat_turn is not None:
                    chat_turn.ensure(conn, lock=lock_turn)
                card_id = post(conn, conversation_id, f"Consultando {decision.tool}", bot_name,
                               "mcp", {"server": google_plugins.SERVER, "tool": decision.tool,
                                       "arguments": decision.arguments, "why": decision.why,
                                       "bot_name": bot_name,
                                       "status": "running", "read_only": True})
                result = google_plugins.run(conn, owner.company_id, owner.user_id, bot_id,
                                            decision.tool, decision.arguments)
                update_card(conn, card_id, "error" if result.error else "done",
                            result=result.result[:RESULT_LIMIT])
            return result
        if decision.server == desktop.SERVER:
            # Ferramentas do computador da pessoa (app desktop pareado): leitura
            # roda direto; escrita/terminal abrem programa só com aprovação.
            if bot_id is None or not allow_external_ai:
                return ToolResult(server=decision.server, tool=decision.tool,
                                  arguments=decision.arguments, error=True,
                                  result="Computador não autorizado.")
            machine_id = desktop.machine_for_owner(owner.user_id)
            if machine_id is None:
                return ToolResult(server=decision.server, tool=decision.tool,
                                  arguments=decision.arguments, error=True,
                                  result="O app desktop não está conectado agora. Abra o ZaiZai "
                                         "no computador da pessoa e tente de novo.")
            available = {spec.name for spec in desktop.specs_for_owner(owner.user_id, bot_id)}
            if decision.tool not in available:
                return ToolResult(server=decision.server, tool=decision.tool,
                                  arguments=decision.arguments, error=True,
                                  result="Essa ferramenta do computador não está disponível "
                                         "(sem permissão nas configurações do app).")
            is_write = decision.tool in desktop.WRITE_TOOLS

            def execute_tool() -> ToolResult:
                try:
                    text = desktop.run_tool_sync(machine_id, decision.tool, decision.arguments)
                    result = ToolResult(server=decision.server, tool=decision.tool,
                                        arguments=decision.arguments, result=text)
                except desktop.DesktopOffline as exc:
                    result = ToolResult(server=decision.server, tool=decision.tool,
                                        arguments=decision.arguments, error=True, result=str(exc))
                except desktop.DesktopRpcError as exc:
                    result = ToolResult(server=decision.server, tool=decision.tool,
                                        arguments=decision.arguments, error=True, result=str(exc))
                if bot_id is not None:
                    desktop.log_activity_for_bot(
                        bot_id, decision.tool,
                        desktop.activity_target(decision.arguments),
                        "erro" if result.error else "ok", machine_id)
                return result

            if is_write:
                allowed_by = approval_rules.allowed(
                    conn, owner.company_id, owner.user_id, bot_id, conversation_id,
                    desktop.SERVER, decision.tool,
                )
                if not allowed_by:
                    with conn.transaction():
                        if chat_turn is not None:
                            chat_turn.ensure(conn, lock=lock_turn)
                        payload = {
                            "server": desktop.SERVER, "tool": decision.tool,
                            "arguments": decision.arguments, "why": decision.why,
                            "bot_name": bot_name, "bot_id": str(bot_id),
                            "action": "computer_call", "status": "review",
                            "read_only": False,
                        }
                        card_id = post(conn, conversation_id, f"Usar {decision.tool}",
                                       bot_name, "approval", payload)
                        conn.execute(
                            """INSERT INTO approvals (conversation_id, message_id, action, payload)
                               VALUES (%s, %s, 'computer_call', %s)""",
                            (conversation_id, card_id, Jsonb(payload)),
                        )
                    desktop.notify_owner_sync(owner.user_id, {
                        "title": f"{bot_name} pede sua aprovação",
                        "body": f"{decision.tool} no seu computador",
                        "url": f"/?bot={bot_id}",
                    })
                    return None
                with conn.transaction():
                    if chat_turn is not None:
                        chat_turn.ensure(conn, lock=lock_turn)
                    card_id = post(conn, conversation_id, f"Usando {decision.tool}", bot_name,
                                   "mcp", {"server": desktop.SERVER, "tool": decision.tool,
                                           "arguments": decision.arguments, "why": decision.why,
                                           "bot_name": bot_name, "bot_id": str(bot_id),
                                           "action": "computer_call", "status": "running",
                                           "read_only": False, "allowed_by": allowed_by})
                result = execute_tool()
                with conn.transaction():
                    if chat_turn is not None:
                        chat_turn.ensure(conn, lock=lock_turn)
                    update_card(conn, card_id, "error" if result.error else "done",
                                result=result.result[:RESULT_LIMIT])
                    enterprise.audit(conn, owner.company_id, owner.user_id,
                                     "computer.executed",
                                     f"{desktop.SERVER} · {decision.tool}")
                return result
            with conn.transaction():
                if chat_turn is not None:
                    chat_turn.ensure(conn, lock=lock_turn)
                card_id = post(conn, conversation_id, f"Consultando {decision.tool}", bot_name,
                               "mcp", {"server": desktop.SERVER, "tool": decision.tool,
                                       "arguments": decision.arguments, "why": decision.why,
                                       "bot_name": bot_name,
                                       "status": "running", "read_only": True})
            result = execute_tool()
            with conn.transaction():
                if chat_turn is not None:
                    chat_turn.ensure(conn, lock=lock_turn)
                update_card(conn, card_id, "error" if result.error else "done",
                            result=result.result[:RESULT_LIMIT])
            return result
        tools = of(bot)
        found = tools.find(decision.server, decision.tool) if tools else None
        if found is None:
            return ToolResult(
                server=decision.server, tool=decision.tool, arguments=decision.arguments, error=True,
                result="Essa ferramenta não está ligada para este bot. Use só as de tools.",
            )
        row, spec = found
        card = {
            "server_id": str(row["id"]), "server": row["name"], "tool": spec.name,
            "arguments": decision.arguments, "why": decision.why, "bot_name": bot_name,
        }
        if spec.read_only:
            with conn.transaction():
                if chat_turn is not None:
                    chat_turn.ensure(conn, lock=lock_turn)
                card_id = post(conn, conversation_id, f"Usando {spec.name}", bot_name, "mcp",
                               {**card, "status": "running", "read_only": True})
            result = mcp.run(owner, row, spec.name, decision.arguments, allow_external_ai)
            with conn.transaction():
                if chat_turn is not None:
                    chat_turn.ensure(conn, lock=lock_turn)
                update_card(conn, card_id, "error" if result.error else "done",
                                 result=result.result[:RESULT_LIMIT])
            return result
        assert bot is not None
        # Direto sem cartão quando o agente tem autonomia externa ligada ou quando uma
        # regra salva pela pessoa permite esta ferramenta (nesta conversa/sempre).
        # A permissão é relida no momento da ação; não é inferida do prompt/modelo.
        note: dict[str, Any] = {}
        free = autonomy.free_call(
            conn, owner.company_id, owner.user_id, bot_ids[id(bot)], spec.name, decision.arguments)
        if allow_external_ai and free and not mcp_catalog.protected(row["app"]):
            note = {"allowed_by": free}
        else:
            scope = approval_rules.allowed(
                conn, owner.company_id, owner.user_id, bot_ids[id(bot)], conversation_id,
                str(row["id"]), spec.name, decision.arguments,
            )
            if scope:
                note = {"allowed_by": scope}
        if note:
            with conn.transaction():
                if chat_turn is not None:
                    chat_turn.ensure(conn, lock=lock_turn)
                card_id = post(conn, conversation_id, f"Usando {spec.name}", bot_name, "mcp",
                               {**card, "status": "running", "read_only": False, **note})
            result = manifest.run_mcp(conn, owner, row, spec.name, decision.arguments, allow_external_ai)
            with conn.transaction():
                update_card(conn, card_id, "error" if result.error else "done",
                            result=result.result[:RESULT_LIMIT])
            return result
        with conn.transaction():
            if chat_turn is not None:
                chat_turn.ensure(conn, lock=lock_turn)
            to = None if mcp_catalog.protected(row["app"]) else approval_rules.recipient_of(spec.name, decision.arguments)
            payload = {**card, "action": "mcp_call", "bot_id": str(bot_ids[id(bot)]),
                       "status": "review", **({"recipient": to} if to else {})}
            card_id = post(conn, conversation_id, f"Usar {spec.name}", bot_name, "approval", payload)
            conn.execute(
                """INSERT INTO approvals (conversation_id, message_id, action, payload)
                   VALUES (%s, %s, 'mcp_call', %s)""",
                (conversation_id, card_id, Jsonb(payload)),
            )
        return None

    machines: dict[UUID, str | None] = {}

    def dev_repo(bot: BotProfile | None) -> str | None:
        bot_id = bot_ids.get(id(bot)) if bot is not None else None
        if bot_id is None:
            return None
        if bot_id not in machines:
            with conn.transaction():
                machine = workstation.load(conn, owner, bot_id)
            machines[bot_id] = machine.label if machine else None
        return machines[bot_id]

    def develop(bot: BotProfile | None, decision: Develop, bot_name: str) -> str:
        assert bot is not None
        bot_id = bot_ids[id(bot)]
        with conn.transaction():
            machine = workstation.load(conn, owner, bot_id)
            if machine is None:
                text = "Configure a máquina de desenvolvimento nas configurações do bot."
                post(conn, conversation_id, text, bot_name)
                return text
            branch = workstation.branch_for(decision.goal)
            payload = {
                "bot_id": str(bot_id), "bot_name": bot_name, "goal": decision.goal, "repo": machine.repo,
                "label": machine.label,
                "base": machine.base_branch, "branch": branch, "agent": machine.agent,
                "status": "queued", "step": "Na fila da máquina…", "log": [],
            }
            card_id = post(conn, conversation_id, f"Programando em {machine.label}: {decision.goal}",
                           bot_name, "dev", payload)
            enqueue(conn, conversation_id, card_id, bot_id, bot_name, "dev", decision.goal, payload=payload)
        if not machine.repo:
            return f"Comecei a trabalhar na {machine.label}."
        return f"Comecei a programar em {machine.repo}, na branch {branch}."

    def install(bot: BotProfile | None, decision: InstallMcp, bot_name: str) -> None:
        """O agente propõe instalar um MCP; nada é instalado sem a aprovação no cartão."""
        bot_id = bot_ids.get(id(bot)) if bot is not None else None
        with conn.transaction():
            if chat_turn is not None:
                chat_turn.ensure(conn, lock=lock_turn)
            payload = {
                "action": "install_mcp", "name": decision.name, "url": decision.url,
                "token_header": decision.token_header, "why": decision.why,
                "bot_name": bot_name, "bot_id": str(bot_id) if bot_id else None,
                "status": "review",
            }
            card_id = post(conn, conversation_id, f"Instalar o servidor MCP {decision.name}",
                           bot_name, "approval", payload)
            conn.execute(
                """INSERT INTO approvals (conversation_id, message_id, action, payload)
                   VALUES (%s, %s, 'install_mcp', %s)""",
                (conversation_id, card_id, Jsonb(payload)),
            )

    return ToolHooks(specs, run, dev_repo=dev_repo, develop=develop, install=install, access=ask_access)


def conclude(
    conn: Connection, job: dict, status: str, result: str, *, quiet: bool = False,
    payload: dict | None = None,
) -> None:
    """Fecha a execução. quiet: a rotina não achou nada novo, então o card mostra um resumo
    curto e nenhuma mensagem nova incomoda a pessoa."""
    with conn.transaction():
        extra: dict[str, Any] = {"result": result[:1500]} if job.get("kind") == "routine" else {}
        if quiet:
            extra["quiet"] = True
        update_card(conn, job["card_id"], status, step=None, **extra)
        updated = conn.execute(
            """UPDATE agent_jobs SET state = 'finished',
                   payload = CASE WHEN kind = 'browse' THEN NULL
                                  WHEN kind IN ('routine', 'delegate')
                                    THEN payload - 'task_browse' - 'result' - 'browse_checkpoint'
                                  ELSE payload END
               WHERE id = %s AND state <> 'finished' RETURNING id""",
            (job["id"],),
        ).fetchone()
        if updated and not quiet:
            post(conn, job["conversation_id"], result, job["bot_name"], "text", payload)
    if updated and not quiet and job.get("kind") in {"routine", "delegate"}:
        # Aviso no app desktop da pessoa (a janela decide se está em foco).
        # A leitura roda em transação própria: solta, abriria uma implícita que
        # só fechava quando a fila esvaziasse (o resto viraria savepoint).
        try:
            with conn.transaction():
                owner_row = conn.execute(
                    "SELECT user_id FROM conversations WHERE id = %s",
                    (job["conversation_id"],)).fetchone()
            if owner_row:
                desktop.notify_owner_sync(owner_row["user_id"], {
                    "title": "Rotina concluída" if job["kind"] == "routine" else "Tarefa concluída",
                    "body": result[:140],
                    "url": f"/?bot={job['bot_id']}" if job.get("bot_id") else "/",
                })
        except Exception:  # noqa: BLE001 - aviso nunca derruba a conclusão
            logger.debug("Notificação de conclusão falhou.", exc_info=True)


def stop_bot_browse(conn: Connection, bot_id: UUID) -> int:
    """Conclui as navegações abertas do bot — mesmo quando o agente já morreu no
    serviço (cartão órfão em 'running' que o botão Parar não destravava)."""
    stopped = 0
    with conn.transaction():
        rows = conn.execute(
            """SELECT j.* FROM agent_jobs j
               WHERE j.bot_id = %s AND j.kind = 'browse' AND j.state <> 'finished'
               ORDER BY j.id""",
            (bot_id,),
        ).fetchall()
        for row in rows:
            conclude(conn, dict(row), "error", "Parado pela pessoa.")
            stopped += 1
    return stopped


_last_expire_at = 0.0


def expire_stale_browse(conn: Connection) -> bool:
    """Navegação de mais de 30 min que nenhum worker executa é órfã: conclui o cartão para
    não ficar girando para sempre na tela. Quem trabalha segura a trava do job e não expira."""
    global _last_expire_at
    now = time.monotonic()
    if now - _last_expire_at < 60:
        return False
    _last_expire_at = now
    # Em transação própria: SELECT solto deixaria transação implícita aberta e o prune
    # de sessões viraria savepoint sem commit (sessions travada).
    with conn.transaction():
        rows = conn.execute(
            """SELECT j.* FROM agent_jobs j
               WHERE j.kind = 'browse' AND j.state <> 'finished'
                 AND j.created_at < clock_timestamp() - interval '30 minutes'""",
        ).fetchall()
    expired = False
    for row in rows:
        with conn.transaction():
            free = conn.execute("SELECT pg_try_advisory_lock(%s) AS free", (-row["id"],)).fetchone()["free"]
        if not free:
            continue
        try:
            with conn.transaction():
                open_job = conn.execute(
                    "SELECT 1 FROM agent_jobs WHERE id = %s AND state <> 'finished'", (row["id"],)).fetchone()
            if open_job is None:
                continue
            expired = True
            conclude(conn, dict(row), "error",
                     "A navegação expirou sem concluir. Abra o navegador para conferir onde parou.")
        finally:
            with conn.transaction():
                conn.execute("SELECT pg_advisory_unlock(%s)", (-row["id"],))
        logger.warning("navegação expirada concluída job=%s bot=%s", row["id"], row["bot_id"])
    return expired


def execute(conn: Connection, job: dict) -> None:
    """Roda o job já marcando quem iniciou (auditoria): rotina/vigia/delegação ou pessoa."""
    data = job.get("payload") or {}
    if job["kind"] == "routine":
        scope = initiator.initiator_scope("routine", str(data.get("routine_id") or "") or None)
    elif job["kind"] == "delegate":
        scope = initiator.initiator_scope(
            "delegate", str(job["bot_id"]) if job.get("bot_id") else None)
    elif job["kind"] == "watch":
        scope = initiator.initiator_scope("watch", str(data.get("watch_id") or "") or None)
    else:
        scope = initiator.initiator_scope("person")
    with scope:
        _execute_inner(conn, job)


def _execute_inner(conn: Connection, job: dict) -> None:
    chat_turn = browse_chat_turn(conn, job)
    if chat_turn is not None:
        chat_turn.ensure(conn)
    if job["bot_id"] is None:
        conclude(conn, job, "error", "O bot responsável pela tarefa foi excluído.")
        return
    data = job["payload"] or {}
    browser_result = data.get("result") if job["kind"] == "browse" else None
    interrupted = job["state"] == "running" and job["kind"] == "browse" and browser_result is None
    reattach = False
    if interrupted:
        try:
            existing = browser.agent_state(job["bot_id"])
        except browser.BrowserUnavailable:
            existing = {}
        reattach = existing.get("run_id") == job["id"]
        if not data.get("read_only") or (not reattach and data.get("browse_retried")):
            if reattach:
                browser.agent_finish(job["bot_id"])
            conclude(
                conn, job, "error",
                "A navegação foi interrompida por um reinício. Abra o navegador para conferir onde parou."
                " Para continuar, inicie uma nova tarefa.",
            )
            return

    if job["state"] == "running" and job["kind"] == "routine" and not data.get("task_browse"):
        conclude(conn, job, "error", "Esta execução da rotina foi interrompida por um reinício. "
                 "Ela roda de novo no próximo horário, ou use Rodar agora em Tarefas.")
        return

    owner = IntegrationOwner(job["company_id"], job["user_id"])
    with conn.transaction():
        if chat_turn is not None:
            chat_turn.ensure(conn, lock=True)
        profile = conn.execute(
            """SELECT name, instructions, focus, tone, model_tier, skills FROM bots
               WHERE id = %s AND company_id = %s AND user_id = %s""",
            (job["bot_id"], owner.company_id, owner.user_id),
        ).fetchone()
        if profile is None:
            conclude(conn, job, "error", "O bot responsável pela tarefa foi excluído.")
            return
        integration = active_integration(conn, owner)
        conn.execute("UPDATE agent_jobs SET state = 'running' WHERE id = %s", (job["id"],))
        if interrupted and not reattach:
            conn.execute(
                "UPDATE agent_jobs SET payload = payload || '{\"browse_retried\": true}'::jsonb WHERE id = %s",
                (job["id"],),
            )
        if browser_result is None:
            update_card(conn, job["card_id"], "running")
    bot = BotProfile(**profile).with_skills()
    bot = bot.model_copy(update={"instructions": desktop.augment_instructions(
        conn, job["bot_id"], owner.user_id, bot.instructions)})
    build, byok = workspace_provider(owner, integration, job["allow_external_ai"])
    if job["kind"] == "browse":
        result: ToolResult | None
        if browser_result is not None:
            result = ToolResult.model_validate(browser_result)
        else:
            result = agent.Run(agent.AgentJob(
                company_id=owner.company_id, user_id=owner.user_id,
                conversation_id=job["conversation_id"], conversation_bot_id=job["conversation_bot_id"],
                bot_id=job["bot_id"], profile=bot, goal=job["goal"], start_url=job["start_url"],
                card_id=job["card_id"], byok=byok, tier=credits.agent_tier(bot.model_tier),
                read_only=(job["payload"] or {}).get("read_only") is True,
                provider_factory=partial(build, credits.agent_tier(bot.model_tier)),
                capture_page=data.get("capture_page", False), **access.grants(data),
            ), conn, chat_turn=chat_turn).run(job["id"], resume="turn" in data, reattach=reattach)
        if result is not None:
            resume_browse(conn, job, owner, bot, build, byok, result, chat_turn)
        return

    if job["kind"] in {"routine", "delegate"}:
        run_background_task(conn, job, owner, bot, build, byok)
        return
    if job["kind"] == "mcp":
        run_tool(conn, job, owner, bot, build, byok)
        return
    if job["kind"] == "google":
        run_google_tool(conn, job, owner, bot, build, byok)
        return
    if job["kind"] == "computer":
        run_computer_tool(conn, job, owner, bot, build, byok)
        return
    if job["kind"] == "dev":
        develop(conn, job, owner, bot)
        return
    if job["kind"] == "dev_push":
        push_work(conn, job, owner)
        return



def resume_browse(
    conn: Connection, job: dict, owner: IntegrationOwner, bot: BotProfile,
    build: Callable[[str], LLMProvider], byok: bool, result: ToolResult,
    chat_turn: ChatTurn | None = None,
) -> None:
    """Entrega o resultado do navegador ao turno que pediu a consulta."""
    data = job["payload"]
    conversation_id = job["conversation_id"]
    allow_external_ai = job["allow_external_ai"]
    context = ChatContext.model_validate(data["turn"])
    context.think = data.get("think", False)
    context.tier = data.get("tier")
    context.tool_results.append(result)
    attachment_ids = [UUID(value) for value in data.get("attachment_ids", [])]
    # O resultado da navegação já está salvo. A continuação, seus efeitos no chat e a
    # conclusão da fila são uma transação, assim um reinício não repete a entrega.
    with conn.transaction(), usage.recording() as calls:
        if chat_turn is not None:
            chat_turn.ensure(conn)
        try:
            files = attachments.owned(conn, owner.company_id, owner.user_id, attachment_ids)
        except attachments.AttachmentError as exc:
            post(conn, conversation_id, str(exc), bot.name)
        else:
            context.attachments, context.images = attachments.for_context(files)
            context.related_chats = chat_history.related_chats(
                conn, owner.company_id, owner.user_id, conversation_id, context.message, since=job["context_cleared_at"],
            )
            context.memories = memory.load(
                conn, owner.company_id, owner.user_id, query=context.message, since=job["context_cleared_at"],
            )
            teammates = conn.execute(
                """SELECT id, name, instructions, focus, tone, model_tier, skills FROM bots
                   WHERE company_id = %s AND user_id = %s AND id <> %s AND name = ANY(%s)""",
                (owner.company_id, owner.user_id, job["bot_id"], [mate.name for mate in context.team]),
            ).fetchall()
            team = [(row["id"], BotProfile(**row).with_skills()) for row in teammates]
            bot_ids = {id(profile): bot_id for bot_id, profile in team}
            bot_ids[id(bot)] = job["bot_id"]
            meter = credits.Meter(conn, owner.company_id, owner.user_id, byok)
            billing = credits.TurnBilling(meter, build, calls, bot_ids)

            def on_browse(profile: BotProfile, choice: Browse, card_id: int, steps: int) -> None:
                queue_browse(
                    conn, meter, conversation_id, card_id, bot_ids[id(profile)], profile, choice,
                    context, steps, attachment_ids, chat_turn=chat_turn,
                )

            def on_delegate(sender: BotProfile | None, decision: Delegate) -> bool:
                for target_id, target in [*team, (job["bot_id"], bot)]:
                    if target is not sender and target.name.casefold() == decision.teammate.casefold():
                        propose(conn, conversation_id, target_id, target.name, decision.task,
                                sender.name if sender else bot.name)
                        return True
                return False

            try:
                run_turn(
                    conn, owner.company_id, conversation_id, context, [bot],
                    roster=[(profile.name, profile) for _, profile in team],
                    on_browse=on_browse, billing=billing, on_delegate=on_delegate,
                    tools=chat_tools(
                        conn, owner, allow_external_ai, conversation_id, bot_ids, chat_turn=chat_turn, lock_turn=False,
                    ),
                    memory=memory_hooks(
                        conn, owner.company_id, owner.user_id, context,
                        conversation_id=conversation_id, since=job["context_cleared_at"],
                    ),
                    resumed_steps=data["steps"], chat_turn=chat_turn,
                )
            except ProviderError:
                # O turno já registrou o erro do provedor no chat.
                pass
        if chat_turn is not None:
            chat_turn.ensure(conn, lock=True)
        usage.save(conn, owner.company_id, owner.user_id, job["conversation_bot_id"], calls)
        conn.execute("UPDATE agent_jobs SET state = 'finished', payload = NULL WHERE id = %s", (job["id"],))


def last_result(conn: Connection, job: dict) -> str | None:
    """O que a rotina entregou na execução anterior, para o bot ver se há algo novo."""
    routine_id = (job.get("payload") or {}).get("routine_id")
    if not routine_id:
        return None
    row = conn.execute(
        """SELECT payload->>'result' AS result FROM messages
           WHERE conversation_id = %s AND kind = 'routine' AND id < %s
               AND payload->>'routine_id' = %s AND payload->>'status' = 'done' AND payload ? 'result'
               AND payload->>'quiet' IS DISTINCT FROM 'true'
           ORDER BY id DESC LIMIT 1""",
        (job["conversation_id"], job["card_id"], routine_id),
    ).fetchone()
    return row["result"] if row else None


def run_background_task(
    conn: Connection, job: dict, owner: IntegrationOwner, bot: BotProfile,
    build: Callable[[str], LLMProvider], byok: bool,
) -> None:
    routine = job["kind"] == "routine"
    data = job["payload"] or {}
    pending = data.get("task_browse")
    saved_result = data.get("result")
    with conn.transaction():
        update_card(conn, job["card_id"], "running", step="Trabalhando…")
        last = last_result(conn, job) if routine else None
        goal_check = goals.for_routine(conn, owner.company_id, owner.user_id, data.get("routine_id")) if routine else None
        memories = memory.load(conn, owner.company_id, owner.user_id, query=job["goal"]) if routine else []
        docs = memory.load_docs(conn, owner.company_id, owner.user_id)
        summary_row = conn.execute(
            "SELECT context_summary FROM conversations WHERE id = %s", (job["conversation_id"],),
        ).fetchone()
        context_summary = summary_row["context_summary"] if summary_row else ""

    if pending:
        context = ChatContext.model_validate(pending["context"])
        context.memories = memories
        context.think = routine
        with conn.transaction():
            try:
                files = attachments.owned(conn, owner.company_id, owner.user_id, [UUID(item["id"]) for item in pending["files"]])
            except attachments.AttachmentError as exc:
                conclude(conn, job, "error", str(exc))
                return
        if sum(item["size"] for item in files) <= python_sandbox.MAX_INPUT:
            context.sandbox_files = attachments.for_sandbox(files)
    else:
        history: list[ChatMessage] = []
        goal = job["goal"]
        if not routine:
            # Delegação autossuficiente: histórico da origem + skill da tarefa entram no contexto.
            history = [
                ChatMessage.model_validate(item)
                for item in (data.get("context") or [])
                if isinstance(item, dict) and item.get("content")
            ]
            goal += bot_skills.skill_block_for(goal, bot.focus)
            if history:
                goal += (
                    "\n\nO histórico acima é a conversa de origem desta tarefa: use-o como fonte "
                    "do conteúdo referenciado; não diga que é o início da conversa."
                )
        context = ChatContext(
            history=history, recent_checks=[],
            message=routines.run_message(goal) if routine else goal,
            bot=bot, routine=routine, delegated=not routine, agent_mode=True,
            last_result=last, memories=memories, think=routine,
            agent_doc=docs.get("agents", ""), memory_doc=memory.curated(docs),
            context_summary=context_summary or "",
        )
    meter = credits.Meter(conn, owner.company_id, owner.user_id, byok)
    hooks = goals.check_hooks(conn, owner, job["bot_id"], goal_check, lambda allow: chat_tools(
        conn, owner, allow, job["conversation_id"], {id(bot): job["bot_id"]})) if goal_check else None
    def on_step(_bot: BotProfile | None, text: str) -> None:
        with conn.transaction():
            update_card(conn, job["card_id"], "running", step=text)

    reattach = False
    if pending and saved_result is None:
        recovery = retry_task_browser(conn, job, pending)
        if recovery is None:
            return
        reattach = recovery
    while True:
        if pending:
            result = ToolResult.model_validate(saved_result) if saved_result else run_background_browser(
                conn, job, owner, bot, build, byok, pending, reattach=reattach,
            )
            if result is None:
                return
            context.tool_results.append(result)
        # Sem transação em volta: ela prenderia o saldo da empresa, e com ele as respostas de todos
        # os colegas, até a tarefa acabar. Cada etapa se cobra; a entrega fecha numa transação só.
        with usage.recording() as calls:
            billing = credits.TurnBilling(meter, build, calls, {id(bot): job["bot_id"]})
            outcome = run_turn(
                conn, owner.company_id, job["conversation_id"], context, [bot], billing=billing, task_mode=True, tools=hooks,
                on_step=on_step, resumed_steps=pending["steps"] if pending else 0,
                task_artifacts=pending["files"] if pending else None,
            )
        with conn.transaction():
            usage.save(conn, owner.company_id, owner.user_id, job["conversation_bot_id"], calls)
            if isinstance(outcome, TaskDelivery):
                conclude(conn, job, outcome.status, outcome.text, quiet=outcome.quiet or bool(goal_check), payload=outcome.payload)
                return
            if not isinstance(outcome, TaskBrowse):
                conclude(conn, job, "error", "Não consegui entregar o resultado desta tarefa.")
                return
            pending = save_task_browser(conn, job, context, outcome)
            saved_result = None
            reattach = False


def retry_task_browser(conn: Connection, job: dict, pending: dict) -> bool | None:
    """Devolve se a sessão continua viva, ou None quando a tarefa já encerrou."""
    try:
        existing = browser.agent_state(job["bot_id"])
    except browser.BrowserUnavailable:
        existing = {}
    if existing.get("run_id") == job["id"]:
        return True
    if pending.get("retried"):
        text = "A leitura foi interrompida. Execute a tarefa novamente para consultar o site."
        with conn.transaction():
            update_card(conn, pending["card_id"], "error", step=None)
            conclude(conn, job, "error", text)
        return None
    with conn.transaction():
        conn.execute(
            """UPDATE agent_jobs SET payload = jsonb_set(payload, '{task_browse,retried}', 'true') WHERE id = %s""",
            (job["id"],),
        )
    return False


def save_task_browser(conn: Connection, job: dict, context: ChatContext, outcome: TaskBrowse) -> dict:
    choice = outcome.decision
    update_card(conn, job["card_id"], "running", step="Usando o navegador…")
    card_id = post(conn, job["conversation_id"], f"Vou usar meu navegador para: {choice.goal}", job["bot_name"], "browse", {
        "bot_id": str(job["bot_id"]), "bot_name": job["bot_name"], "goal": choice.goal, "status": "queued",
        "step": "Abrindo o navegador…", "steps": [], "silent_push": True,
    })
    pending = {
        "card_id": card_id, "goal": choice.goal, "url": choice.url, "steps": outcome.steps, "files": outcome.files,
        "context": context.model_dump(mode="json", exclude={"bot", "tools", "dev_repo", "memories"}),
    }
    conn.execute(
        """UPDATE agent_jobs SET payload = (coalesce(payload, '{}'::jsonb) - 'result' - 'browse_checkpoint') || %s
           WHERE id = %s""",
        (Jsonb({"task_browse": pending}), job["id"]),
    )
    return pending


def run_background_browser(
    conn: Connection, job: dict, owner: IntegrationOwner, bot: BotProfile,
    build: Callable[[str], LLMProvider], byok: bool, pending: dict, *, reattach: bool = False,
) -> ToolResult | None:
    run = agent.Run(agent.AgentJob(
        company_id=owner.company_id, user_id=owner.user_id,
        conversation_id=job["conversation_id"], conversation_bot_id=job["conversation_bot_id"],
        bot_id=job["bot_id"], profile=bot, goal=pending["goal"], start_url=pending["url"],
        card_id=pending["card_id"], byok=byok, tier=credits.agent_tier(bot.model_tier), read_only=True,
        provider_factory=partial(build, credits.agent_tier(bot.model_tier)),
        capture_page=agent.wants_screenshot(job["goal"]),
    ), conn)
    result = run.run(job["id"], resume=True, reattach=reattach)
    if result is None:
        with conn.transaction():
            update_card(conn, job["card_id"], routine_outcome(run.card.get("status")), step=None)
    return result


BROWSE_OUTCOMES = {"done", "partial", "ask", "limit", "stopped"}


def routine_outcome(status: object) -> str:
    return status if isinstance(status, str) and status in BROWSE_OUTCOMES else "error"


def run_tool(
    conn: Connection, job: dict, owner: IntegrationOwner, bot: BotProfile,
    build: Callable[[str], LLMProvider], byok: bool,
) -> None:
    """Ferramenta MCP aprovada no chat: roda, mostra o resultado no cartão e o bot responde."""
    data = job["payload"] or {}
    if job["state"] == "running":
        # Reinício no meio: a ferramenta pode ter rodado. Não repete uma ação com efeito.
        conclude(conn, job, "error", f"A chamada de {data.get('tool')} foi interrompida por um "
                 "reinício. Confira no serviço antes de pedir de novo.")
        return
    with conn.transaction():
        conn.execute("UPDATE agent_jobs SET state = 'running' WHERE id = %s", (job["id"],))
        row = conn.execute(
            """SELECT s.id, s.name, s.url, s.token_header, s.encrypted_token, s.encrypted_oauth, s.app
               FROM mcp_servers s JOIN bot_mcp_servers b ON b.server_id = s.id
               WHERE s.id = %s AND b.bot_id = %s AND s.company_id = %s AND s.user_id = %s""",
            (data.get("server_id"), job["bot_id"], owner.company_id, owner.user_id),
        ).fetchone()
    if row is None:
        conclude(conn, job, "error", "O servidor MCP foi removido ou desligado deste bot.")
        return
    result = manifest.run_mcp(conn, owner, row, str(data.get("tool")), data.get("arguments") or {},
                     job["allow_external_ai"])
    status = "error" if result.error else "done"
    with conn.transaction():
        update_card(conn, job["card_id"], status, result=result.result[:RESULT_LIMIT])
        enterprise.audit(conn, owner.company_id, owner.user_id, "tool.executed",
                         f"{data.get('server')} · {data.get('tool')}")
    meter = credits.Meter(conn, owner.company_id, owner.user_id, byok)
    fallback = f"{'Deu erro ao usar' if result.error else 'Usei'} {result.tool}: {result.result[:900]}"
    try:
        with conn.transaction(), usage.recording() as calls:
            with meter.reserve(bot.model_tier) as plan:
                history = conn.execute(
                    """SELECT m.role, m.content, m.bot_name FROM messages m
                       JOIN conversations c ON c.id = m.conversation_id
                       WHERE c.id = %s AND m.kind = 'text' AND m.id > c.cleared_through_message_id
                       ORDER BY m.id DESC LIMIT 8""",
                    (job["conversation_id"],),
                ).fetchall()
                decision = build(plan.tier).decide(ChatContext(
                    history=[ChatMessage(**item) for item in reversed(history)], recent_checks=[],
                    message=f"A pessoa aprovou e a ferramenta {result.tool} rodou. Conte o resultado.",
                    bot=bot, tool_results=[result],
                ))
                meter.charge(plan, credits.credits_for(plan.tier, calls), job["bot_id"], "reply")
            usage.save(conn, owner.company_id, owner.user_id, job["conversation_bot_id"], calls)
        text = decision.text if isinstance(decision, Reply) else fallback
    except (credits.LimitReached, ProviderError):
        text = fallback
    conclude(conn, job, status, text)


def run_google_tool(
    conn: Connection, job: dict, owner: IntegrationOwner, bot: BotProfile,
    build: Callable[[str], LLMProvider], byok: bool,
) -> None:
    """Ação no Google aprovada no chat: roda, mostra o resultado no cartão e o bot responde."""
    data = job["payload"] or {}
    if job["state"] == "running":
        # Reinício no meio: a ação pode ter rodado. Não repete uma alteração com efeito.
        conclude(conn, job, "error", f"A ação {data.get('tool')} foi interrompida por um "
                 "reinício. Confira no Google antes de pedir de novo.")
        return
    if not job["allow_external_ai"]:
        # A política é relida na execução: desligar depois da aprovação cancela a alteração.
        conclude(conn, job, "error", "O administrador desligou as integrações externas; "
                 f"a ação {data.get('tool')} no Google não foi executada.")
        return
    with conn.transaction():
        conn.execute("UPDATE agent_jobs SET state = 'running' WHERE id = %s", (job["id"],))
    result = google_plugins.run(conn, owner.company_id, owner.user_id, job["bot_id"],
                                str(data.get("tool")), data.get("arguments") or {})
    status = "error" if result.error else "done"
    with conn.transaction():
        update_card(conn, job["card_id"], status, result=result.result[:RESULT_LIMIT])
        enterprise.audit(conn, owner.company_id, owner.user_id, "google.executed",
                         f"{data.get('server')} · {data.get('tool')}")
    meter = credits.Meter(conn, owner.company_id, owner.user_id, byok)
    fallback = f"{'Deu erro ao usar' if result.error else 'Usei'} {result.tool}: {result.result[:900]}"
    try:
        with conn.transaction(), usage.recording() as calls:
            with meter.reserve(bot.model_tier) as plan:
                history = conn.execute(
                    """SELECT m.role, m.content, m.bot_name FROM messages m
                       JOIN conversations c ON c.id = m.conversation_id
                       WHERE c.id = %s AND m.kind = 'text' AND m.id > c.cleared_through_message_id
                       ORDER BY m.id DESC LIMIT 8""",
                    (job["conversation_id"],),
                ).fetchall()
                decision = build(plan.tier).decide(ChatContext(
                    history=[ChatMessage(**item) for item in reversed(history)], recent_checks=[],
                    message=f"A pessoa aprovou e a ação {result.tool} no Google rodou. Conte o resultado.",
                    bot=bot, tool_results=[result],
                ))
                meter.charge(plan, credits.credits_for(plan.tier, calls), job["bot_id"], "reply")
            usage.save(conn, owner.company_id, owner.user_id, job["conversation_bot_id"], calls)
        text = decision.text if isinstance(decision, Reply) else fallback
    except (credits.LimitReached, ProviderError):
        text = fallback
    conclude(conn, job, status, text)


def run_computer_tool(
    conn: Connection, job: dict, owner: IntegrationOwner, bot: BotProfile,
    build: Callable[[str], LLMProvider], byok: bool,
) -> None:
    """Ação no computador aprovada no chat: roda no app desktop e o bot responde."""
    data = job["payload"] or {}
    if job["state"] == "running":
        conclude(conn, job, "error", f"A ação {data.get('tool')} foi interrompida por um "
                 "reinício. Confira no computador antes de pedir de novo.")
        return
    if not job["allow_external_ai"]:
        conclude(conn, job, "error", "O administrador desligou as integrações externas; "
                 f"a ação {data.get('tool')} no computador não foi executada.")
        return
    # A leitura roda em transação própria: solta no worker, abriria uma
    # implícita e o resto do job viraria savepoint sem commitar.
    with conn.transaction():
        computer_enabled = (desktop.bot_computer_enabled(conn, job["bot_id"])
                            if job["bot_id"] else False)
    if job["bot_id"] and not computer_enabled:
        # A permissão é relida na execução: desligar depois da aprovação cancela.
        conclude(conn, job, "error", "O uso do computador foi desligado para este bot; "
                 f"a ação {data.get('tool')} no computador não foi executada.")
        return
    machine_id = desktop.machine_for_owner(owner.user_id)
    if machine_id is None:
        conclude(conn, job, "error", "O app desktop não está conectado agora; "
                 f"a ação {data.get('tool')} no computador não foi executada.")
        return
    with conn.transaction():
        conn.execute("UPDATE agent_jobs SET state = 'running' WHERE id = %s", (job["id"],))
    try:
        text = desktop.run_tool_sync(
            machine_id, str(data.get("tool")), data.get("arguments") or {})
        result = ToolResult(server=str(data.get("server") or desktop.SERVER),
                            tool=str(data.get("tool")), arguments=data.get("arguments") or {},
                            result=text)
    except (desktop.DesktopOffline, desktop.DesktopRpcError) as exc:
        result = ToolResult(server=str(data.get("server") or desktop.SERVER),
                            tool=str(data.get("tool")), arguments=data.get("arguments") or {},
                            error=True, result=str(exc))
    status = "error" if result.error else "done"
    desktop.log_activity_for_bot(
        job["bot_id"], str(data.get("tool") or ""),
        desktop.activity_target(data.get("arguments") or {}),
        "erro" if result.error else "ok", machine_id)
    with conn.transaction():
        update_card(conn, job["card_id"], status, result=result.result[:RESULT_LIMIT])
        enterprise.audit(conn, owner.company_id, owner.user_id, "computer.executed",
                         f"{data.get('server')} · {data.get('tool')}")
    meter = credits.Meter(conn, owner.company_id, owner.user_id, byok)
    fallback = f"{'Deu erro ao usar' if result.error else 'Usei'} {result.tool} no computador: {result.result[:900]}"
    try:
        with conn.transaction(), usage.recording() as calls:
            with meter.reserve(bot.model_tier) as plan:
                history = conn.execute(
                    """SELECT m.role, m.content, m.bot_name FROM messages m
                       JOIN conversations c ON c.id = m.conversation_id
                       WHERE c.id = %s AND m.kind = 'text' AND m.id > c.cleared_through_message_id
                       ORDER BY m.id DESC LIMIT 8""",
                    (job["conversation_id"],),
                ).fetchall()
                decision = build(plan.tier).decide(ChatContext(
                    history=[ChatMessage(**item) for item in reversed(history)], recent_checks=[],
                    message=f"A pessoa aprovou e a ferramenta {result.tool} rodou no computador "
                            "dela. Conte o resultado.",
                    bot=bot, tool_results=[result],
                ))
                meter.charge(plan, credits.credits_for(plan.tier, calls), job["bot_id"], "reply")
            usage.save(conn, owner.company_id, owner.user_id, job["conversation_bot_id"], calls)
        text = decision.text if isinstance(decision, Reply) else fallback
    except (credits.LimitReached, ProviderError):
        text = fallback
    conclude(conn, job, status, text)


DEV_POLL_SECONDS = 3
DEV_MAX_SECONDS = 45 * 60


def develop(conn: Connection, job: dict, owner: IntegrationOwner, bot: BotProfile) -> None:
    """Programa na máquina do bot, mostra o resultado e pede para subir. Nunca sobe sozinho."""
    # Se o worker reiniciar no meio, job_id já está salvo e ele volta a acompanhar a mesma tarefa.
    data = dict(job["payload"] or {})
    with conn.transaction():
        conn.execute("UPDATE agent_jobs SET state = 'running' WHERE id = %s", (job["id"],))
        machine = workstation.load(conn, owner, job["bot_id"])
        try:
            if machine is None:
                raise workstation.SetupError("A máquina de desenvolvimento deste bot foi removida.")
            if machine.agent != "demo" and not job["allow_external_ai"]:
                raise workstation.SetupError("O administrador desligou as APIs externas.")
            github, key = workstation.secrets_for(conn, owner, machine)
        except workstation.SetupError as exc:
            conclude(conn, job, "error", str(exc))
            return
    try:
        if not data.get("job_id"):
            from .platform import int_setting

            started = workstation.start(machine.key, {
                "repo": machine.repo, "base": machine.base_branch,
                "branch": data["branch"] if machine.repo else machine.base_branch,
                "goal": job["goal"], "agent": machine.agent, "agent_key": key, "github_token": github,
                "author": bot.name,
                "timeout": int_setting("workstation_job_timeout", "WORKSTATION_JOB_TIMEOUT", 1800, 60, 3600),
                **workstation.endpoint_for(machine, conn),
            })
            data["job_id"] = started["id"]
            with conn.transaction():
                conn.execute(
                    "UPDATE agent_jobs SET payload = payload || %s WHERE id = %s",
                    (Jsonb({"job_id": started["id"]}), job["id"]),
                )
        deadline = time.monotonic() + DEV_MAX_SECONDS
        last_step = None
        while True:
            state = workstation.job(machine.key, data["job_id"])
            snapshot = (state["step"], len(state.get("log") or []), (state.get("log") or [""])[-1:])
            if snapshot != last_step:
                last_step = snapshot
                with conn.transaction():
                    update_card(conn, job["card_id"], "running", step=state["step"])
                    conn.execute(
                        "UPDATE messages SET payload = payload || %s WHERE id = %s",
                        (Jsonb({"log": (state.get("log") or [])[-12:]}), job["card_id"]),
                    )
            if state["state"] in ("done", "error") or time.monotonic() > deadline:
                break
            time.sleep(DEV_POLL_SECONDS)
    except (workstation.Unavailable, workstation.SetupError) as exc:
        conclude(conn, job, "error", f"A máquina de desenvolvimento falhou: {exc}")
        return
    if state["state"] != "done":
        conclude(conn, job, "error", state.get("error") or "A tarefa passou do tempo limite.")
        return
    result = state["result"] or {}
    summary = str(result.get("summary") or "").strip()
    with conn.transaction():
        conn.execute(
            "UPDATE messages SET payload = payload || %s WHERE id = %s",
            (Jsonb({"result": result}), job["card_id"]),
        )
        if not result.get("changed"):
            conclude(conn, job, "done", "Terminei sem mudar nenhum arquivo. " + (summary[-600:] or ""))
            return
        if result.get("local"):
            # Pasta de trabalho da empresa: fica salvo lá, não há GitHub para onde subir.
            files = result.get("files") or []
            conclude(
                conn, job, "done",
                f"Pronto, salvei na pasta de trabalho da empresa: {len(files)} "
                f"{'arquivo' if len(files) == 1 else 'arquivos'} ({', '.join(files[:6])}"
                f"{'…' if len(files) > 6 else ''}).\n\n{summary[-900:]}".strip(),
            )
            return
        approval = {
            "action": "dev_push", "bot_id": str(job["bot_id"]), "bot_name": job["bot_name"],
            "repo": data["repo"], "base": data["base"], "branch": data["branch"],
            "commit": result.get("commit"),
        }
        # Publicar código só no nível mais alto: "Faz e me avisa" ainda pergunta.
        granted = autonomy.level(conn, owner.company_id, owner.user_id, job["bot_id"])
        if granted == "full" and job["allow_external_ai"]:
            enqueue(conn, job["conversation_id"], job["card_id"], job["bot_id"], job["bot_name"],
                    "dev_push", f"Subir {data['branch']} para {data['base']}",
                    payload={**approval, "target": data["base"]})
            conclude(conn, job, "queued", f"Terminei o trabalho. Publicando em {data['base']} automaticamente.")
            return
        conn.execute(
            """INSERT INTO approvals (conversation_id, message_id, action, payload)
               VALUES (%s, %s, 'dev_push', %s)""",
            (job["conversation_id"], job["card_id"], Jsonb(approval)),
        )
        files = result.get("files") or []
        warning = (
            " Atenção: mexi em workflows do GitHub Actions (.github/workflows)."
            if result.get("workflows") else ""
        )
        conclude(
            conn, job, "review",
            f"Terminei na branch {data['branch']}: {len(files)} "
            f"{'arquivo alterado' if len(files) == 1 else 'arquivos alterados'}.{warning} "
            f"Posso subir para {data['base']}? Se preferir, envio só a branch para você revisar.",
        )


def push_work(conn: Connection, job: dict, owner: IntegrationOwner) -> None:
    data = job["payload"] or {}
    if job["state"] == "running":
        conclude(conn, job, "push_error", "O envio foi interrompido por um reinício. Confira no GitHub "
                 "e peça de novo se precisar.")
        return
    with conn.transaction():
        conn.execute("UPDATE agent_jobs SET state = 'running' WHERE id = %s", (job["id"],))
        machine = workstation.load(conn, owner, job["bot_id"])
        try:
            if machine is None or machine.repo != data.get("repo"):
                raise workstation.SetupError("A máquina deste bot mudou de repositório.")
            github, _key = workstation.secrets_for(conn, owner, machine)
        except workstation.SetupError as exc:
            conclude(conn, job, "push_error", str(exc))
            return
    if not github:
        conclude(conn, job, "push_error", "Falta o token do GitHub na máquina deste bot.")
        return
    try:
        pushed = workstation.push(job["bot_id"], {
            "repo": data["repo"], "branch": data["branch"], "target": data["target"], "github_token": github,
        })
    except (workstation.Unavailable, workstation.SetupError) as exc:
        message = str(exc)
        if "rejected" in message or "non-fast-forward" in message or "fetch first" in message:
            message = (f"{data['target']} andou desde que comecei. Peça para eu atualizar a branch "
                       "ou envie só a branch e abra um PR.")
        conclude(conn, job, "push_error", f"Não consegui subir: {message}")
        return
    commit = str(pushed.get("commit") or "")[:10]
    with conn.transaction():
        update_card(conn, job["card_id"], "pushed", target=data["target"])
    conclude(conn, job, "pushed", f"Subi para {data['target']} em {data['repo']} (commit {commit}).")


def process_one(conn: Connection) -> bool:
    expire_stale_browse(conn)
    with conn.transaction():
        candidates = conn.execute(
            """SELECT j.id, j.bot_id FROM agent_jobs j JOIN conversations c ON c.id = j.conversation_id
               JOIN users u ON u.company_id = c.company_id AND u.id = c.user_id
               JOIN companies company ON company.id = c.company_id
               WHERE j.state <> 'finished' AND (NOT company.is_demo OR %s)
               ORDER BY j.id LIMIT 50""",
            (demo_mode(),),
        ).fetchall()
    for candidate in candidates:
        # Namespace negativo e separado dos locks de franquia/migração.
        lock = -candidate["id"]
        bot_id = candidate["bot_id"]
        with conn.transaction():
            if bot_id is not None and not conn.execute(
                "SELECT pg_try_advisory_lock(%s, hashtext(%s::text)) AS acquired", (BOT_JOB_LOCK, bot_id),
            ).fetchone()["acquired"]:
                continue
            acquired = conn.execute(
                "SELECT pg_try_advisory_lock(%s) AS acquired", (lock,)
            ).fetchone()["acquired"]
            if not acquired and bot_id is not None:
                conn.execute("SELECT pg_advisory_unlock(%s, hashtext(%s::text))", (BOT_JOB_LOCK, bot_id))
        if not acquired:
            continue
        try:
            with conn.transaction():
                job = conn.execute(
                    """SELECT j.*, c.company_id, c.user_id, c.bot_id AS conversation_bot_id,
                              c.context_cleared_at, company.allow_external_ai, u.disabled_at, company.suspended_at,
                              company_closed(company.plan_status, company.trial_ends_at) AS closed
                       FROM agent_jobs j JOIN conversations c ON c.id = j.conversation_id
                       JOIN users u ON u.company_id = c.company_id AND u.id = c.user_id
                       JOIN companies company ON company.id = c.company_id
                       WHERE j.id = %s AND j.state <> 'finished'""",
                    (candidate["id"],),
                ).fetchone()
            if job is None:
                continue
            if job["disabled_at"] is not None:
                conclude(conn, job, "error", "A conta responsável pela tarefa está suspensa.")
            elif job["suspended_at"] is not None:
                conclude(conn, job, "error", "O acesso desta empresa está suspenso.")
            elif job["closed"]:
                conclude(conn, job, "error", trial.CLOSED)
            else:
                trace.follow(execute, conn, job)
            return True
        except TurnCancelled:
            return True
        finally:
            with conn.transaction():
                conn.execute("SELECT pg_advisory_unlock(%s)", (lock,))
                if bot_id is not None:
                    conn.execute("SELECT pg_advisory_unlock(%s, hashtext(%s::text))", (BOT_JOB_LOCK, bot_id))
    return False


_last_prune_at = 0.0


def prune_all_sessions(conn: Connection) -> None:
    """Limpeza global de sessões expiradas fora do caminho do login (com timeout de lock)."""
    global _last_prune_at
    now = time.monotonic()
    if now - _last_prune_at < 60:
        return
    _last_prune_at = now
    try:
        with conn.transaction():
            conn.execute("SET LOCAL lock_timeout = '3s'")
            conn.execute("DELETE FROM sessions WHERE expires_at <= clock_timestamp()")
    except Error:
        logger.warning("Prune global de sessões falhou; tenta de novo no próximo ciclo.",
                       exc_info=True)


def run_worker(stop: Event) -> None:
    while not stop.is_set():
        try:
            with connect() as conn:
                while not stop.is_set():
                    if not process_one(conn):
                        expire_stale_browse(conn)
                        prune_all_sessions(conn)
                        close_leftover_transaction(conn, "agent-worker")
                        stop.wait(1)
        except Error:
            logger.exception("Falha no worker de agentes. Nova tentativa em 2 segundos.")
            stop.wait(2)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    heartbeat.start()
    workers = min(8, max(1, int(os.getenv("AGENT_JOB_WORKERS") or "2")))
    stop = shutdown.stop_on_sigterm()
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="agent-job") as pool:
        futures = [pool.submit(run_worker, stop) for _ in range(workers)]
        try:
            done, _ = wait(futures, return_when=FIRST_EXCEPTION)
            for future in done:
                future.result()
        finally:
            stop.set()


if __name__ == "__main__":
    main()
