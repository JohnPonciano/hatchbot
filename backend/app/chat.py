import re
from collections import Counter
from collections.abc import Callable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb

from . import access, attachments, bot_skills, cards, claims, context_room, memory as bot_memory, public_pages, python_sandbox, subagents
from .actions import post, post_campaign_check
from .credits import LimitReached, Plan, TurnBilling
from .db import Connection
from .leads import check_leads, check_summary
from .providers import (
    HANNI_NAME,
    REPLY_LIMIT,
    TASK_BUILTINS,
    BotProfile,
    Browse,
    CampaignFailures,
    ChatContext,
    ChatMessage,
    Check,
    Decision,
    LLMProvider,
    Misstep,
    ProviderError,
    PageNeedsBrowser,
    Recall,
    ReadPage,
    Review,
    RoutineRequest,
    Schedule,
    Source,
    SuggestBot,
    Delegate,
    InstallMcp,
    Builtin,
    BuiltinContext,
    BuiltinResult,
    Develop,
    FileContent,
    FileContext,
    Forget,
    MakeFile, OpenSkill,
    ShowCard,
    Subagents,
    Memory,
    Remember,
    Reply,
    ToolResult,
    ToolSpec,
    UseTool,
    WatchRequest,
    configured_provider,
    daily_news_request,
    daily_news_search,
    page_result,
    proposal_conflict,
    repeated_browse,
    requested_interval,
    normalize,
)
from .routines import proposal as routine_proposal
from .step_labels import BUILTIN_LABELS, STEP_LABELS, step_label
from .turns import ChatTurn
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
# Recebe o bot, a decisão, o ID do card e o número da etapa que pediu a navegação.
OnBrowse = Callable[[BotProfile, Browse, int, int], None]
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


# Etapas de consulta (ferramentas, código, memória) que um bot faz seguidas antes de responder.
MAX_STEPS = 12
# Rotina e delegação rodam sem ninguém esperando na tela: cabe mais trabalho.
TASK_MAX_STEPS = 20
# Escolhas inválidas que voltam para o modelo corrigir. Na última, ele só pode fechar a resposta.
MAX_MISSTEPS = 2
# Mantido pelo nome antigo: quantas chamadas MCP cabem numa mensagem.
MAX_TOOL_CALLS = MAX_STEPS


OnStep = Callable[[BotProfile | None, str], None]


@dataclass
class MemoryOutcome:
    """Resultado de um remember: o texto para o modelo e, se virou cartão, o id pendente."""

    text: str
    pending_id: str | None = None
    fact: str = ""


@dataclass
class MemoryHooks:
    """Memória longa dos bots: a API monta, com a pessoa e a empresa da conversa."""

    remember: Callable[[BotProfile | None, str, int | None], MemoryOutcome]
    forget: Callable[[BotProfile | None, Memory], str]


def memory_hooks(
    conn: Connection, company_id: UUID, user_id: UUID, context: ChatContext, *,
    conversation_id: UUID | None = None, since: datetime | None = None,
) -> MemoryHooks:
    def name(bot: BotProfile | None) -> str:
        return HANNI_NAME if bot is None else bot.name

    def remember(bot: BotProfile | None, fact: str, replaces: int | None = None) -> MemoryOutcome:
        # Pedido explícito da pessoa confirma na hora; o que o bot forma por conta
        # própria vira cartão de confirmação e não entra na memória antes do OK dela.
        pending = conversation_id is not None and not bot_memory.asked_to_remember(context.message)
        old = next((item for item in context.memories if item.n == replaces), None)
        text, pending_id, stored = bot_memory.remember(
            conn, company_id, user_id, name(bot), fact, pending=pending, conversation_id=conversation_id, replaces=old)
        if pending_id is not None and conversation_id is not None:
            message_id = post(
                conn, conversation_id, f"Posso {'trocar' if old else 'guardar'} isto na memória? {stored}", name(bot), "status",
                {"action": "memory_proposal", "memory_id": pending_id,
                 "fact": stored, "status": "pending", **({"replaces": old.text} if old else {})},
            )
            with conn.transaction():
                conn.execute(
                    "UPDATE bot_memories SET message_id = %s WHERE id = %s",
                    (message_id, pending_id),
                )
        else:
            # A próxima etapa já vê o item novo.
            with conn.transaction():
                # Em transação própria: um SELECT solto abriria uma implícita e o rollback do fim
                # do turno apagaria as respostas.
                context.memories = bot_memory.load(
                    conn, company_id, user_id, query=context.message, since=since,
                )
        return MemoryOutcome(text=text, pending_id=pending_id, fact=stored)

    def forget(bot: BotProfile | None, item: Memory) -> str:
        text = bot_memory.forget(conn, company_id, user_id, item)
        with conn.transaction():
            context.memories = bot_memory.load(conn, company_id, user_id, query=context.message, since=since)
        return text

    return MemoryHooks(remember, forget)


@dataclass
class ToolHooks:
    """Ferramentas que o bot vê no turno e como cada chamada roda.

    run devolve o resultado quando a ferramenta rodou (só leitura) e None quando postou um
    cartão pedindo aprovação. Os dois caminhos já registram o cartão na conversa.
    """

    specs: Callable[[BotProfile | None], list[ToolSpec]]
    run: Callable[[BotProfile | None, UseTool, str], ToolResult | None]
    # Instalação de servidor MCP proposta pelo agente: vira cartão de aprovação no chat.
    install: Callable[[BotProfile | None, InstallMcp, str], None] | None = None
    # Máquina de desenvolvimento: o repositório do bot e o que fazer com um pedido de código.
    dev_repo: Callable[[BotProfile | None], str | None] = lambda _bot: None
    develop: Callable[[BotProfile | None, Develop, str], str] | None = None
    # Pede no chat um serviço que falta e guarda o turno. True quando postou o cartão.
    access: Callable[[BotProfile, UseTool, str, ChatContext, int], bool] | None = None


class BrowserFallback(Browse):
    """Ação interna, produzida pelo chat após uma leitura pública falhar."""


def browser_fallback(context: ChatContext, bot: BotProfile | None, url: str | None = None) -> BrowserFallback | None:
    if bot is None or not context.agent_mode or context.last_step:
        return None
    links = set()
    for match in re.finditer(r"""https?://[^\s<>"'`]+""", context.message, re.IGNORECASE):
        try:
            links.add(str(public_pages.url_for_read(match.group().rstrip(".,;!?)]}"))))
        except public_pages.PageError:
            return None
    if len(links) != 1:
        return None
    (link,) = links
    if url is not None and url != link:
        return None
    goal = ("Leia esta página e cite o endereço como fonte. Se exigir interação, peça "
            "que a pessoa assuma o controle. Pedido: ")
    return BrowserFallback(url=link, goal=goal + context.message[:500 - len(goal)])


def write_file(
    provider: LLMProvider, decision: Any, context: ChatContext, bot: BotProfile | None
) -> FileContent | BuiltinResult | BrowserFallback | str | None:
    """A segunda etapa de make_file e de builtin_tool, com o mesmo modelo e na mesma cobrança:
    escrever o conteúdo do arquivo ou rodar a ferramenta embutida."""
    if isinstance(decision, ReadPage):
        try:
            read = getattr(provider, "read_page", page_result)
            return read(decision.url)
        except PageNeedsBrowser as exc:
            return browser_fallback(context, bot, decision.url) or str(exc)
        except ProviderError as exc:
            return str(exc)
    if isinstance(decision, Builtin):
        # Quem decide se a ferramenta existe é o provedor: run_builtin recusa as que não oferece.
        if decision.tool == "image_search" and not context.images:
            return "Me manda a foto junto da mensagem que eu procuro de onde ela vem."
        try:
            return provider.run_builtin(BuiltinContext(
                tool=decision.tool,
                task=decision.task,
                message=context.message,
                bot=bot,
                attachments=context.attachments,
                recent_files=context.recent_files,
                images=context.images,
                sandbox_files=context.sandbox_files,
                tool_results=context.tool_results,
                related_chats=context.related_chats,
            ))
        except ProviderError as exc:
            if decision.tool == "web_search":
                fallback = browser_fallback(context, bot)
                if fallback:
                    return fallback
            return f"Não consegui usar a ferramenta agora. {exc}"
    if not isinstance(decision, MakeFile):
        return None
    try:
        return provider.write_file(FileContext(
            name=decision.name,
            format=decision.format,
            brief=decision.brief,
            message=context.message,
            bot=bot,
            attachments=context.attachments,
            recent_files=context.recent_files,
            tool_results=context.tool_results,
            related_chats=context.related_chats,
        ))
    except ProviderError as exc:
        return f"Não consegui escrever o arquivo agora. {exc}"


def builtin_reply(
    conn: Connection, conversation_id: UUID, decision: Builtin | ReadPage, made: Any, bot_name: str
) -> str:
    """Posta a resposta da ferramenta embutida, com a galeria de imagens ou o código que rodou."""
    tool = decision.tool if isinstance(decision, Builtin) else "web_ler_pagina"
    if not isinstance(made, BuiltinResult):
        text = made if isinstance(made, str) else "Não consegui usar a ferramenta agora."
        post(conn, conversation_id, text, bot_name)
        return text
    text = made.text or BUILTIN_LABELS[tool]
    payload: dict[str, Any] = {"builtin_tool": tool}
    if made.images:
        payload["found_images"] = [image.model_dump() for image in made.images]
    if made.code:
        payload["code_runs"] = [run.model_dump() for run in made.code]
    if made.sources:
        payload["sources"] = [source.model_dump() for source in made.sources]
    post(conn, conversation_id, text, bot_name, "text", payload)
    found = f" ({len(made.images)} imagens mostradas no chat)" if made.images else ""
    return text + found


def builtin_card(
    conn: Connection, conversation_id: UUID, decision: Builtin | ReadPage, made: Any, bot_name: str,
    *, show: bool = True,
) -> ToolResult:
    """Uma etapa do loop: mostra o que a ferramenta embutida fez (galeria, código) e devolve
    o resultado para o bot continuar e responder."""
    tool = decision.tool if isinstance(decision, Builtin) else "web_ler_pagina"
    arguments = {"task": decision.task} if isinstance(decision, Builtin) else {"url": decision.url}
    if not isinstance(made, BuiltinResult):
        text = made if isinstance(made, str) else "Não consegui usar a ferramenta agora."
        return ToolResult(server="ZaiZai", tool=tool, arguments=arguments,
                          result=text, error=True)
    payload: dict[str, Any] = {"builtin_tool": tool, "step": True}
    if made.images:
        payload["found_images"] = [image.model_dump() for image in made.images]
    if made.code:
        payload["code_runs"] = [run.model_dump() for run in made.code]
    if made.sources:
        payload["sources"] = [source.model_dump() for source in made.sources]
    if show and (made.images or made.code or made.sources):
        post(conn, conversation_id, BUILTIN_LABELS[tool], bot_name, "text", payload)
    details = [made.text] if made.text else []
    for run in made.code:
        details.append(f"Código:\n{run.code[:1500]}\nSaída:\n{run.output[:1500]}")
    if made.images:
        details.append(f"{len(made.images)} imagens já aparecem no chat para a pessoa.")
    if made.sources:
        details.append(("Fontes (já aparecem no chat): " if show else "Fontes: ") + "; ".join(
            f"{source.title or source.url} ({source.url})" for source in made.sources))
    return ToolResult(server="ZaiZai", tool=tool, arguments=arguments, sources=[item.url for item in made.sources],
                      result=public_pages.shorten("\n\n".join(details), 6000) or "A ferramenta rodou sem saída.")


def web_watch(decision: WatchRequest, context: ChatContext) -> RoutineRequest | Reply:
    """Vigia de algo da internet vira rotina de pesquisa: o bot busca e manda o que importa."""
    goal = f"Pesquisar novidades sobre {decision.what} e mandar um resumo curto do que for importante"
    if decision.urgent_when:
        goal += f", destacando: {decision.urgent_when}"
    text = normalize(context.message)
    interval = requested_interval(text) or (
        decision.interval_minutes if decision.interval_minutes >= 60 else 1440
    )
    if not 15 <= interval <= 10080:
        return Reply(text="Essa frequência não é suportada. Escolha entre 15 minutos e 7 dias.")
    clock = re.search(r"\bas (\d{1,2})(?:[:h](\d{2})|h)\b", text)
    at = None
    if clock:
        hour, minute = int(clock[1]), int(clock[2] or "0")
        if hour >= 24 or minute >= 60 or interval % 1440:
            return Reply(text="Esse horário não é suportado nessa frequência. Escolha uma rotina diária com horário válido.")
        at = f"{hour:02d}:{minute:02d}"
    routine = RoutineRequest(goal=goal[:1000], interval_minutes=interval, at=at)
    if reason := proposal_conflict(context, routine):
        return Reply(text=f"{reason} Como você quer agendar essa tarefa?")
    return routine


WEB_HINT = "Posso buscar na web para conferir as informações atuais e trazer os links das fontes."
FRESH_DATA = re.compile(
    r"\b(?:precos?|cotac\w*|dolar|euro|bitcoin|clima|previsao do tempo|placar|"
    r"resultados? dos jogos|noticias?|manchetes?)\b"
)
CURRENT = re.compile(r"\b(?:hoje|agora|atuais?|atualmente|recente\w*|do dia)\b")
EXPLICIT_WEB = re.compile(r"\b(?:busc\w*|pesquis\w*|consult\w*) (?:na internet|na web|no google)\b")
LOCAL_REFERENCE = re.compile(r"\b(?:neste chat|no anexo|na planilha|que (?:mandei|enviei|mencionei|te falei))\b")
WITHOUT_WEB = re.compile(
    r"\b(?:sem (?:pesquisar|buscar|consultar|usar a (?:web|internet)|internet|pesquisa)|"
    r"nao (?:pesquis[ae]|busque|consult[ae]|use a (?:web|internet)))\b"
)


def web_search_suggestion(provider: LLMProvider, context: ChatContext, decision: Reply) -> Reply:
    text = normalize(context.message)
    supports = getattr(provider, "supports_web_search", None)
    eligible = (
        callable(supports) and supports() and text and not WITHOUT_WEB.search(text)
        and not requested_interval(context.message)
        and not context.search_requested and not context.research_requested
        and not context.routine and not context.delegated
        and not any(result.tool in {"web_search", "deep_research", "x_search", "read_page", "browse"}
                    for result in context.tool_results)
    )
    if not eligible:
        return decision.model_copy(update={"suggest_web_search": False})
    # Frases inequívocas ganham o botão mesmo quando o modelo devolve só texto.
    fresh_request = (
        not context.tool_results and not context.attachments and not context.images
        and (
            daily_news_request(context) or EXPLICIT_WEB.search(text)
            or (FRESH_DATA.search(text) and CURRENT.search(text) and not LOCAL_REFERENCE.search(text))
        )
    )
    if fresh_request and not re.search(r"https?://", decision.text):
        return decision.model_copy(update={"text": WEB_HINT, "suggest_web_search": True})
    return decision


@dataclass
class TaskDelivery:
    text: str
    status: Literal["done", "partial", "error"] = "done"
    payload: dict[str, Any] | None = None
    quiet: bool = False


@dataclass
class TaskBrowse:
    decision: Browse
    steps: int
    files: list[dict]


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
    tools: ToolHooks | None = None,
    memory: MemoryHooks | None = None,
    on_step: OnStep | None = None,
    on_delta: Callable[[str], None] | None = None,
    resumed_steps: int = 0,
    chat_turn: ChatTurn | None = None,
    task_mode: bool = False,
    task_artifacts: list[dict] | None = None,
) -> TaskDelivery | TaskBrowse | None:
    """Cada bot responde na ordem. Um bot que cita @Colega chama esse colega em seguida.

    Com billing, cada bot responde com o modelo do próprio nível e o gasto vai para o extrato.
    Com on_delta, o texto do reply sai ao vivo enquanto o modelo escreve (provedores que
    implementam decide_streaming; os demais respondem como sempre).
    """
    has_proposal = False
    provider = None
    plan: Plan | None = None
    queue = list(bots)
    answered = queue[:1] if resumed_steps else []
    tool_calls = 0
    steps = resumed_steps
    step_records: list[context_room.StepRecord] = []
    max_steps = TASK_MAX_STEPS if task_mode else MAX_STEPS
    missteps = 0
    again = bool(resumed_steps)
    initial_sandbox_files = list(context.sandbox_files)
    task_files = list(task_artifacts or [])
    task_sources = {
        url: Source(url=url) for result in context.tool_results for url in result.sources
    }

    def delivery(text: str, *, failed: bool = False, interrupted: bool = False, reply: Reply | None = None) -> TaskDelivery:
        payload: dict[str, Any] = {}
        if step_records:
            payload["turn_steps"] = [[record.label, record.ok] for record in step_records]
        if reply and reply.suggestions:
            payload["suggestions"] = reply.suggestions
        if task_files:
            payload["attachments"] = task_files
        if task_sources:
            payload["sources"] = [source.model_dump() for source in task_sources.values()]
        partial = interrupted or any(result.arguments.get("partial") is True for result in context.tool_results)
        quiet = bool(reply and reply.quiet and context.last_result is not None and not (failed or partial or task_files))
        status = "error" if failed else "partial" if partial else "done"
        return TaskDelivery(text, status, payload or None, quiet)

    def salvage(exc: Exception) -> TaskDelivery:
        """Parada no meio de uma tarefa: entrega o que já foi levantado em vez de só o erro."""
        found = subagents.findings(context.tool_results)
        if not found and not task_files:
            return delivery(str(exc), failed=True)
        text = f"Parei antes de terminar. {exc}\n\nO que consegui até aqui:\n\n{found}"
        return delivery(text[:REPLY_LIMIT].strip(), interrupted=True)

    def split(bot: BotProfile | None, provider: LLMProvider, plan: Plan | None, tasks: list[str]) -> ToolResult:
        """Fora da reserva de créditos: o saldo da empresa não fica travado enquanto as partes rodam."""
        shown = -1
        if billing is not None and plan is not None:
            provider, plan = billing.for_parts(provider, plan)

        def tick(done: int) -> bool:
            nonlocal shown
            if chat_turn is not None:
                chat_turn.ensure(conn)
            if done != shown:
                shown = done
                step(bot, f"Subagentes trabalhando… {done} de {len(tasks)} partes prontas")
            return billing is None or plan is None or billing.affords(plan.tier, mark)

        def consult(active: LLMProvider, choice: Builtin | ReadPage, inner: ChatContext) -> ToolResult:
            made = write_file(active, choice, inner, None)
            return builtin_card(conn, conversation_id, choice, made, "", show=False)

        mark = len(billing.calls) if billing is not None else 0
        try:
            return subagents.as_result(subagents.run_team(provider, context, tasks, consult, tick))
        finally:
            if billing is not None and plan is not None:
                billing.settle(bot, plan.tier, mark)

    @contextmanager
    def publish(*, browsing: bool = False):
        with conn.transaction():
            if chat_turn is not None:
                # Admissão da navegação usa a franquia da empresa antes do lock da conversa.
                if browsing and billing is not None:
                    billing.meter.lock_company()
                chat_turn.ensure(conn, lock=not resumed_steps)
            yield

    def step(bot: BotProfile | None, text: str) -> None:
        if on_step is not None:
            on_step(bot, text)

    def decide_with(active: LLMProvider) -> Decision:
        # Context room: antes de cada decisão, resultados antigos dobram e o
        # histórico de passos é relido — turno longo não repete o que já falhou.
        context.tool_results = context_room.fold_results(context.tool_results)
        context.step_history = context_room.render_step_history(step_records)
        streaming = getattr(active, "decide_streaming", None)
        if streaming is not None and on_delta is not None and not claims.guarded(context):
            decision = streaming(context, on_delta)
        else:
            decision = active.decide(context)
        if chat_turn is not None:
            chat_turn.ensure(conn)
        if isinstance(decision, Browse) and (context.last_step or repeated_browse(context, decision)):
            result = next(
                (item for item in reversed(context.tool_results) if item.server == "ZaiZai" and item.tool == "browse"),
                None,
            )
            if result:
                return Reply(text=result.result[:REPLY_LIMIT])
            return Reply(text="Cheguei ao limite de etapas deste pedido.")
        if reason := proposal_conflict(context, decision):
            # Vigia da internet com frequência pedida vira rotina no run_turn; não vira pergunta.
            if not (isinstance(decision, WatchRequest) and decision.source == "outro"
                    and requested_interval(context.message)):
                return Reply(text=f"{reason} Como você quer agendar essa tarefa?")
        return claims.require_sources(context, decision)

    def keep_going(bot: BotProfile | None, result: ToolResult) -> None:
        """Etapa de consulta feita: o resultado entra no contexto e o mesmo bot continua."""
        nonlocal again
        context.tool_results.append(result)
        step_records.append(context_room.StepRecord(
            label=STEP_LABELS.get(result.tool, result.tool or result.server),
            ok=not result.error,
            detail=context_room.summarize_result(result.result),
        ))
        queue.insert(0, bot)
        again = True

    def decide(provider: LLMProvider) -> Decision:
        if context.research_requested and not context.tool_results:
            return Builtin(tool="deep_research", task=context.message)
        if context.search_requested and not context.tool_results:
            if daily_news_request(context):
                return daily_news_search(context)
            return Builtin(tool="web_search", task=context.message)
        return decide_with(provider)

    def execute_decision(
        provider: LLMProvider, bot: BotProfile | None,
    ) -> tuple[Decision, FileContent | BuiltinResult | BrowserFallback | str | None]:
        decision = decide(provider)
        if task_mode:
            if isinstance(decision, (ReadPage, Browse)) or (
                isinstance(decision, Builtin) and decision.tool != "code_interpreter"
            ):
                if WITHOUT_WEB.search(normalize(context.message)):
                    raise Misstep("A pesquisa foi desativada neste pedido.")
            # UseTool: só a conferência de meta recebe ferramentas aqui, e todas de leitura.
            if not isinstance(decision, (Reply, ReadPage, Browse, MakeFile, Builtin, Subagents, OpenSkill, *((UseTool,) if tools else ()))) or (
                isinstance(decision, Builtin) and decision.tool not in TASK_BUILTINS
            ):
                raise Misstep("Esta tarefa só pode consultar fontes, analisar dados e gerar arquivos.")
            if context.last_step and isinstance(decision, (ReadPage, Browse, Builtin)):
                raise Misstep("Cheguei ao limite de etapas antes de terminar a tarefa.")
        if isinstance(decision, OpenSkill) and (context.last_step or decision.skill in context.skill_guides):
            raise Misstep("Siga com o que você já tem e responda.")
        if isinstance(decision, Subagents) and not context.can_split:
            raise Misstep("Não dá para dividir o trabalho agora. Faça as partes você mesmo, uma por vez.")
        if isinstance(decision, Reply) and chat_turn is not None:
            decision = web_search_suggestion(provider, context, decision)
        label = step_label(decision)
        if label:
            step(bot, label)
        if ((isinstance(decision, Subagents) or isinstance(decision, Builtin) and decision.tool == "code_interpreter")
                and not context.sandbox_files and python_sandbox.runtime()):
            with conn.transaction():
                context.sandbox_files = attachments.recent_for_sandbox(
                    conn, company_id, conversation_id, context.recent_files,
                )
        return decision, write_file(provider, decision, context, bot)

    while queue and len(answered) < MAX_BOT_REPLIES:
        if chat_turn is not None:
            chat_turn.ensure(conn)
        bot = queue.pop(0)
        if not again:
            # Bot novo na vez: começa sem resultados de ferramenta de quem veio antes.
            answered.append(bot)
            tool_calls = 0
            steps = missteps = 0
            context.tool_results = []
            context.sandbox_files = list(initial_sandbox_files)
        if not again or steps == resumed_steps:
            bot_skills.start(context, bot, step_records)
        again = False
        context.bot = bot
        context.is_primary = bot is None
        # Na última etapa o bot não vê mais ferramentas: tem que fechar com uma resposta.
        context.last_step = steps >= max_steps - 1 or missteps >= MAX_MISSTEPS
        # O chat retomado depois do navegador roda numa transação só: ali não cabe trabalho longo.
        context.can_split = not context.last_step and (task_mode or not resumed_steps) and not WITHOUT_WEB.search(
            normalize(context.message))
        context.tools = tools.specs(bot) if tools and not context.last_step else []
        context.dev_repo = tools.dev_repo(bot) if tools else None
        bot_name = HANNI_NAME if bot is None else bot.name
        steps += 1
        step(bot, STEP_LABELS["think"] if context.think else "Escrevendo…")
        try:
            if billing is not None:
                with billing.provider(bot, context.tier) as (active_provider, plan):
                    # No modo econômico cada chamada conta: sem subagentes.
                    context.can_split = context.can_split and not plan.econ
                    decision, made = execute_decision(active_provider, bot)
            else:
                if provider is None:
                    provider = (provider_factory or configured_provider)()
                active_provider = provider
                decision, made = execute_decision(provider, bot)
        except LimitReached as exc:
            if task_mode:
                return salvage(exc)
            with publish():
                append_message(conn, conversation_id, "assistant", str(exc), bot_name)
            return
        except ProviderError as exc:
            if isinstance(exc, Misstep) and not context.last_step:
                # Escolha inválida não encerra o trabalho: o motivo volta e o bot tenta de outro jeito.
                missteps += 1
                context.tool_results.append(subagents.correction(exc))
                queue.insert(0, bot)
                again = True
                continue
            if task_mode:
                return salvage(exc)
            with publish():
                append_message(conn, conversation_id, "assistant", str(exc), bot_name)
            raise

        if isinstance(decision, OpenSkill):
            bot_skills.open_in(context, decision.skill, step_records)
            queue.insert(0, bot)
            again = True
            continue

        if isinstance(decision, Subagents):
            result = split(bot, active_provider, plan, decision.tasks)
            task_sources.update((url, Source(url=url)) for url in result.sources)
            if result.sources and not task_mode:
                with publish():
                    post(conn, conversation_id, BUILTIN_LABELS["subagents"], bot_name, "text", {
                        "builtin_tool": "subagents", "step": True,
                        "sources": [{"title": "", "url": url} for url in result.sources[:12]],
                    })
            keep_going(bot, result)
            continue

        if isinstance(decision, Delegate):
            with publish():
                if on_delegate and on_delegate(bot, decision):
                    continue
                post(conn, conversation_id, "Escolha outro bot da equipe para delegar a tarefa.", bot_name)
            continue

        if isinstance(decision, Develop):
            if tools is not None and tools.develop is not None and context.dev_repo:
                with publish():
                    content = tools.develop(bot, decision, bot_name)
            else:
                content = (
                    "Ainda não tenho máquina de desenvolvimento. Configure o repositório nas "
                    "configurações do bot, em Máquina de desenvolvimento."
                )
                with publish():
                    post(conn, conversation_id, content, bot_name)
            context.teammate_replies.append(ChatMessage(role="assistant", content=content, bot_name=bot_name))
            continue

        if isinstance(decision, UseTool):
            if tools is None or not context.tools:
                text = (
                    "Já usei ferramentas demais nesta mensagem. Me diga como quer seguir."
                    if tools is not None and tool_calls else
                    "Não tenho ferramentas MCP ligadas. Ligue um servidor nas configurações do bot."
                )
                with publish():
                    post(conn, conversation_id, text, bot_name)
                continue
            asked = (tools.access is not None and bot is not None and decision.tool == access.TOOL
                     and tools.access(bot, decision, bot_name, context, steps))
            result = None if asked else tools.run(bot, decision, bot_name)
            tool_calls += 1
            if result is None:
                context.teammate_replies.append(ChatMessage(
                    role="assistant", bot_name=bot_name,
                    content=f"Pedi aprovação para usar {decision.tool} ({decision.server}).",
                ))
                continue
            # O mesmo bot responde de novo, agora com o resultado no contexto.
            keep_going(bot, result)
            continue

        if isinstance(decision, InstallMcp):
            with publish():
                if tools is None or tools.install is None:
                    post(conn, conversation_id,
                         "Não tenho como instalar servidores MCP nesta conversa. "
                         "Peça em Integrações, em Servidores MCP.", bot_name)
                else:
                    tools.install(bot, decision, bot_name)
                    context.teammate_replies.append(ChatMessage(
                        role="assistant", bot_name=bot_name,
                        content=f"Pedi aprovação para instalar o servidor MCP {decision.name}.",
                    ))
            continue

        if isinstance(made, BrowserFallback):
            decision = made

        if task_mode:
            if isinstance(decision, Reply):
                results = [item for item in context.tool_results if item.tool != "correcao"]
                failed = bool(results) and all(item.error for item in results)
                return delivery(results[-1].result if failed else decision.text, failed=failed, reply=decision)
            if isinstance(decision, Browse):
                return TaskBrowse(decision, steps, task_files)
            if isinstance(decision, MakeFile):
                assert isinstance(made, (FileContent, str))
                with publish():
                    text, file = attachments.prepare_delivery(conn, company_id, conversation_id, decision, made)
                if file:
                    task_files.append(file)
                return delivery(text, failed=file is None)

        if isinstance(decision, (Builtin, ReadPage)):
            with publish():
                artifact_text = ""
                if isinstance(made, BuiltinResult) and made.artifacts:
                    if task_mode:
                        saved = attachments.save_artifacts(conn, company_id, conversation_id, made.artifacts)
                        task_files.extend(saved)
                        artifact_text = "Arquivos gerados: " + ", ".join(item["name"] for item in saved)
                    else:
                        artifact_text = attachments.deliver_artifacts(
                            conn, company_id, conversation_id, made.artifacts, bot_name,
                        )
                    if isinstance(decision, Builtin) and decision.tool == "code_interpreter":
                        inputs = {item.name: item for item in context.sandbox_files}
                        inputs.update({item.name: item for item in made.artifacts})
                        if sum(len(item.data) for item in inputs.values()) <= python_sandbox.MAX_INPUT:
                            context.sandbox_files = list(inputs.values())
                direct_news = (
                    isinstance(decision, Builtin) and decision.tool == "web_search"
                    and daily_news_request(context)
                )
                if task_mode:
                    if isinstance(made, BuiltinResult):
                        task_sources.update((item.url, item) for item in made.sources)
                elif context.last_step or direct_news or (
                    isinstance(decision, Builtin) and decision.tool in {
                        "deep_research", "generate_image", "edit_image", "generate_video",
                    }
                ):
                    # A busca de manchetes já devolve o resumo e as fontes.
                    content = builtin_reply(conn, conversation_id, decision, made, bot_name)
                    context.teammate_replies.append(
                        ChatMessage(role="assistant", content=content, bot_name=bot_name)
                    )
                    continue
                result = builtin_card(conn, conversation_id, decision, made, bot_name, show=not task_mode)
                if artifact_text:
                    result.result = f"{artifact_text}\n\n{result.result}"
            keep_going(bot, result)
            continue

        if isinstance(decision, ShowCard):
            step(bot, "Montando o cartão…")
            spec = cards.sanitize_card(decision.card.model_dump())
            if spec is not None:
                with publish():
                    post(conn, conversation_id, spec["title"] or "Cartão", bot_name, "result",
                         {"action": "show_card", "card": spec})
                keep_going(bot, ToolResult(
                    server="ZaiZai", tool="show_card",
                    result=(f"Mostrei o cartão '{spec['title']}' para a pessoa. "
                            "Comente os destaques na resposta final, sem repetir os dados inteiros.")))
            else:
                keep_going(bot, ToolResult(
                    server="ZaiZai", tool="show_card", error=True,
                    result="O cartão veio sem dados aproveitáveis. Responda em texto ou monte outro com números reais."))
            continue

        if isinstance(decision, (Remember, Forget)):
            step(bot, STEP_LABELS["remember" if isinstance(decision, Remember) else "forget"])
            with publish():
                pending_card = False
                if memory is None:
                    text = "A memória não está disponível nesta conversa."
                elif isinstance(decision, Remember):
                    outcome = memory.remember(bot, decision.fact, decision.replaces)
                    text = outcome.text
                    # Item pendente já virou cartão no chat; o status comum é só do confirmado.
                    pending_card = outcome.pending_id is not None
                else:
                    item = next((m for m in context.memories if m.n == decision.memory), None)
                    text = memory.forget(bot, item) if item else f"Não existe o item {decision.memory} na memória."
                if not pending_card:
                    post(conn, conversation_id, text, bot_name, "status")
            if context.last_step:
                context.teammate_replies.append(
                    ChatMessage(role="assistant", content=text, bot_name=bot_name)
                )
                continue
            keep_going(bot, ToolResult(server="ZaiZai", tool=decision.action, result=text))
            continue

        if isinstance(decision, MakeFile):
            assert isinstance(made, (FileContent, str))
            with publish():
                content = attachments.deliver(
                    conn, company_id, conversation_id, decision, made, bot_name
                )
            context.teammate_replies.append(
                ChatMessage(role="assistant", content=content, bot_name=bot_name)
            )
            continue

        if isinstance(decision, CampaignFailures):
            with publish():
                post(
                    conn, conversation_id, "Conferindo os disparos da campanha…", bot_name, "status"
                )
            with publish():
                content = post_campaign_check(conn, company_id, conversation_id, bot_name)
            context.teammate_replies.append(
                ChatMessage(role="assistant", content=content, bot_name=bot_name)
            )
            continue

        with publish(browsing=isinstance(decision, Browse)):
            kind: Literal["text", "result", "bot_suggestion", "browse", "watch", "routine"] = "text"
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
                if decision.source == "outro" and requested_interval(context.message):
                    # Vigia da internet com frequência pedida vira rotina de pesquisa.
                    converted = web_watch(decision, context)
                    if isinstance(converted, Reply):
                        content = converted.text
                    else:
                        content, routine_kind, payload = routine_proposal(converted, has_bot=True)
                        kind = "routine" if routine_kind == "routine" else "text"
                else:
                    content, watch_kind, payload = watch_proposal(decision)
                    kind = "watch" if watch_kind == "watch" else "text"
            elif isinstance(decision, RoutineRequest):
                content, routine_kind, payload = routine_proposal(decision, has_bot=bot is not None)
                kind = "routine" if routine_kind == "routine" else "text"
            elif isinstance(decision, Browse):
                content = NO_BROWSER
                if bot is not None and not context.agent_mode:
                    content = "Para eu usar o navegador, ative o modo agente nesta conversa."
                if browse:
                    content = (
                        "A consulta direta falhou. Vou tentar ler o link no navegador."
                        if isinstance(decision, BrowserFallback)
                        else f"Vou usar meu navegador para: {decision.goal}"
                    )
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
            if isinstance(decision, Reply) and decision.suggestions and kind == "text":
                # Próximos passos: o chat mostra como botões que mandam o texto.
                payload = {**(payload or {}), "suggestions": decision.suggestions}
            if isinstance(decision, Reply) and decision.suggest_web_search and chat_turn and kind == "text":
                payload = {**(payload or {}), "web_search_message_id": chat_turn.message_id}
            if kind == "text" and step_records:
                # Registro do que foi feito neste turno, visível na resposta final.
                payload = {**(payload or {}),
                           "turn_steps": [[record.label, record.ok] for record in step_records]}
            message_id = post(conn, conversation_id, content, bot_name, kind, payload)
            if browse and isinstance(decision, Browse) and bot is not None and on_browse:
                on_browse(bot, decision, message_id, steps)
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
    return None
