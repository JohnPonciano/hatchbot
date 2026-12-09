import re
from collections import Counter
from collections.abc import Callable, Sequence
from typing import Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb

from .actions import post, post_campaign_check
from .credits import LimitReached, Plan, TurnBilling
from .db import Connection
from .leads import check_leads, check_summary
from .providers import (
    HANNI_NAME,
    BotProfile,
    Browse,
    CampaignFailures,
    ChatContext,
    ChatMessage,
    Check,
    LLMProvider,
    ProviderError,
    Recall,
    Review,
    Schedule,
    SuggestBot,
    Delegate,
    WatchRequest,
    configured_provider,
)
from .watch import proposal as watch_proposal


def append_message(
    conn: Connection,
    conversation_id: UUID,
    role: str,
    content: str,
    bot_name: str | None = None,
    payload: dict[str, Any] | None = None,
) -> int:
    row = conn.execute(
        """INSERT INTO messages (conversation_id, role, content, bot_name, payload)
           VALUES (%s, %s, %s, %s, %s) RETURNING id""",
        (conversation_id, role, content, bot_name, Jsonb(payload) if payload else None),
    ).fetchone()
    assert row is not None
    return row["id"]


def review_check(context: ChatContext) -> str:
    result = context.turn_check or next(iter(context.recent_checks), None)
    if result is None:
        return "Preciso do resultado de uma checagem para analisar as pendências."
    previous = context.teammate_replies[-1].bot_name if context.teammate_replies else None
    intro = f"Complementando {previous}, " if previous else "Na checagem salva, "
    if not result.missing:
        return f"{intro}todos os leads de demonstração chegaram ao CRM."
    if context.bot and context.bot.focus == "followup":
        return (
            f"{intro}há {len(result.missing)} pendência(s) nos dados de demonstração. "
            "Se quiser acompanhar, diga em quanto tempo devo propor uma nova checagem."
        )
    if context.bot and context.bot.focus == "research":
        return f"{intro}a consulta desta rodada já cobre todos os formulários da empresa."
    sources = Counter(lead.source for lead in result.missing)
    breakdown = "; ".join(f"{origin} ({count})" for origin, count in sources.most_common())
    return f"{intro}as origens das pendências de demonstração são {breakdown}."


MAX_BOT_REPLIES = 4

Roster = Sequence[tuple[str, BotProfile | None]]
# Chamado quando um bot decide usar o navegador: recebe o bot, a decisão e o id do card.
OnBrowse = Callable[[BotProfile, Browse, int], None]
NO_BROWSER = (
    "Eu não tenho navegador próprio. Chame um bot com @Nome e ligue o Modo agente no botão + "
    "para ele navegar por você."
)


def mentioned(text: str, roster: Roster) -> list[BotProfile | None]:
    """Bots citados com @Nome, na ordem em que aparecem. None é a ZaiZai."""
    found: dict[int, tuple[int, BotProfile | None]] = {}
    taken: list[tuple[int, int]] = []
    for name, bot in sorted(roster, key=lambda item: -len(item[0])):
        pattern = re.compile(r"(?<![\w@])@" + re.escape(name) + r"(?!\w)", re.IGNORECASE)
        for match in pattern.finditer(text):
            span = match.span()
            if any(start < span[1] and span[0] < end for start, end in taken):
                continue
            taken.append(span)
            key = id(bot)
            if key not in found or span[0] < found[key][0]:
                found[key] = (span[0], bot)
    return [bot for _, bot in sorted(found.values(), key=lambda item: item[0])]


def run_turn(
    conn: Connection,
    company_id: UUID,
    conversation_id: UUID,
    context: ChatContext,
    bots: Sequence[BotProfile | None],
    provider_factory: Callable[[], LLMProvider] | None = None,
    roster: Roster = (),
    on_browse: OnBrowse | None = None,
    billing: TurnBilling | None = None,
    on_delegate: Callable[[BotProfile | None, Delegate], bool] | None = None,
) -> None:
    """Cada bot responde na ordem. Um bot que cita @Colega chama esse colega em seguida.

    Com billing, cada bot responde com o modelo do próprio nível e o gasto vai para o extrato.
    """
    has_proposal = False
    provider = None
    plan: Plan | None = None
    queue = list(bots)
    answered: list[BotProfile | None] = []
    while queue and len(answered) < MAX_BOT_REPLIES:
        bot = queue.pop(0)
        answered.append(bot)
        context.bot = bot
        context.is_primary = bot is None
        bot_name = HANNI_NAME if bot is None else bot.name
        try:
            if billing is not None:
                with billing.provider(bot) as (active_provider, plan):
                    decision = active_provider.decide(context)
            else:
                if provider is None:
                    provider = (provider_factory or configured_provider)()
                decision = provider.decide(context)
        except LimitReached as exc:
            with conn.transaction():
                append_message(conn, conversation_id, "assistant", str(exc), bot_name)
            return
        except ProviderError as exc:
            with conn.transaction():
                append_message(conn, conversation_id, "assistant", str(exc), bot_name)
            raise

        if isinstance(decision, Delegate):
            with conn.transaction():
                if on_delegate and on_delegate(bot, decision):
                    continue
                post(conn, conversation_id, "Escolha outro bot da equipe para delegar a tarefa.", bot_name)
            continue

        if isinstance(decision, CampaignFailures):
            with conn.transaction():
                post(
                    conn, conversation_id, "Conferindo os disparos da campanha…", bot_name, "status"
                )
            with conn.transaction():
                content = post_campaign_check(conn, company_id, conversation_id, bot_name)
            context.teammate_replies.append(
                ChatMessage(role="assistant", content=content, bot_name=bot_name)
            )
            continue

        with conn.transaction():
            kind: Literal["text", "result", "bot_suggestion", "browse", "watch"] = "text"
            browse = (
                isinstance(decision, Browse) and context.agent_mode
                and bot is not None and on_browse is not None
            )
            payload: dict[str, Any] | None = None
            schedule = isinstance(decision, Schedule) and not has_proposal
            if isinstance(decision, Check) and context.turn_check is None:
                _, context.turn_check = check_leads(conn, company_id, conversation_id)
                content = check_summary(context.turn_check, "Comparei os formulários com o CRM.")
                kind = "result"
                payload = {
                    "action": "check_missing_leads",
                    "title": "Leads fora do CRM",
                    "checked_at": context.turn_check.checked_at,
                    "total": None,
                    "routine": False,
                    "rows": [
                        {"lead_id": lead.lead_id, "source": lead.source}
                        for lead in context.turn_check.missing
                    ],
                }
            elif isinstance(decision, (Check, Review)):
                content = review_check(context)
            elif isinstance(decision, Recall):
                content = (
                    check_summary(
                        context.recent_checks[0], "Na última checagem salva, este foi o resultado."
                    )
                    if context.recent_checks
                    else "Ainda não há uma checagem salva nesta conversa."
                )
            elif isinstance(decision, SuggestBot):
                content = (
                    f"Chame @{HANNI_NAME} para receber uma sugestão de especialista."
                )
                if context.is_primary:
                    content = decision.reason
                    kind = "bot_suggestion"
                    payload = decision.model_dump()
            elif isinstance(decision, Schedule):
                content = (
                    "Vou comparar os formulários com o CRM de novo. Se ainda houver leads "
                    "pendentes, vou avisar você por aqui. Confirme o agendamento para salvar a tarefa."
                    if schedule
                    else "A equipe já apresentou a proposta para essa checagem."
                )
            elif isinstance(decision, WatchRequest):
                content, watch_kind, payload = watch_proposal(decision)
                kind = "watch" if watch_kind == "watch" else "text"
            elif isinstance(decision, Browse):
                content = NO_BROWSER
                if bot is not None and not context.agent_mode:
                    content = "Para eu usar o navegador, ative o modo agente nesta conversa."
                if browse:
                    content = f"Vou usar meu navegador para: {decision.goal}"
                    kind = "browse"
                    payload = {
                        "bot_name": bot_name,
                        "goal": decision.goal,
                        "status": "queued",
                        "step": "Na fila do navegador…",
                        "steps": [],
                    }
            else:
                content = decision.text
            if plan is not None and plan.econ and kind == "text":
                # O chat mostra um selo de modo econômico nessa resposta.
                payload = {"econ": True, "reason": plan.reason}
            message_id = post(conn, conversation_id, content, bot_name, kind, payload)
            if browse and isinstance(decision, Browse) and bot is not None and on_browse:
                on_browse(bot, decision, message_id)
            if isinstance(decision, Schedule) and schedule:
                conn.execute(
                    """INSERT INTO proposals (conversation_id, message_id, action, run_at)
                       VALUES (%s, %s, 'recheck_missing_leads',
                           clock_timestamp() + %s * interval '1 minute')""",
                    (conversation_id, message_id, decision.delay_minutes),
                )
                has_proposal = True
        context.teammate_replies.append(
            ChatMessage(role="assistant", content=content, bot_name=bot_name)
        )
        for teammate in mentioned(content, roster):
            if teammate is not bot and teammate not in answered and teammate not in queue:
                queue.append(teammate)
