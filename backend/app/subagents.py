"""Subagentes: o bot divide uma pesquisa em partes e cada uma roda ao mesmo tempo.

Um subagente só consulta: pesquisa, lê página pública e calcula. Não envia, não grava, não usa o
navegador nem chama outros subagentes, e por isso não precisa de aprovação. As threads não tocam no
banco: quem cobra, mostra o andamento e confere se a pessoa cancelou é o turno que chamou.
"""

import logging
import time
from collections.abc import Callable, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextvars import copy_context
from dataclasses import dataclass, field
from threading import Event

from . import public_pages
from .providers import (
    Builtin,
    ChatContext,
    LLMProvider,
    Misstep,
    ProviderError,
    ReadPage,
    Reply,
    ToolResult,
)

logger = logging.getLogger(__name__)

# Etapas de cada subagente, contando a resposta.
MAX_STEPS = 6
MAX_MISSTEPS = 2
# Depois deste tempo cada parte fecha com o que já tem.
TIME_BUDGET_SECONDS = 180
PART_LIMIT = 3500
TOOLS = frozenset({"web_search", "code_interpreter"})

# Roda a consulta escolhida e devolve o resultado, sem banco.
RunTool = Callable[[LLMProvider, Builtin | ReadPage, ChatContext], ToolResult]


@dataclass
class Part:
    task: str
    text: str
    ok: bool = True
    sources: list[str] = field(default_factory=list)


def correction(exc: ProviderError) -> ToolResult:
    """O erro da escolha volta para o modelo, que tenta de outro jeito."""
    return ToolResult(server="ZaiZai", tool="correcao", error=True, result=(
        f"{exc} Escolha outra ação disponível ou responda com o que já tem."))


def findings(results: Sequence[ToolResult], limit: int = 3000) -> str:
    """O que as consultas já trouxeram, para uma parada no meio não jogar o trabalho fora."""
    useful = [result for result in results if not result.error and result.result.strip()]
    if not useful:
        return ""
    share = limit // len(useful[-3:])
    return "\n\n".join(public_pages.shorten(result.result, share) for result in useful[-3:])


def child_context(parent: ChatContext, task: str) -> ChatContext:
    """Contexto próprio: só o pedido da parte e os arquivos, sem a conversa nem a memória."""
    return ChatContext(
        history=[], recent_checks=[], message=task, bot=parent.bot, delegated=True, subagent=True,
        attachments=parent.attachments, recent_files=parent.recent_files, images=parent.images,
        sandbox_files=list(parent.sandbox_files),
    )


def work(provider: LLMProvider, context: ChatContext, run_tool: RunTool, stop: Event, deadline: float) -> Part:
    task = context.message
    missteps = 0
    problem = "Não terminei esta parte."
    for step in range(MAX_STEPS):
        if stop.is_set():
            break
        context.last_step = step == MAX_STEPS - 1 or missteps >= MAX_MISSTEPS or time.monotonic() > deadline
        try:
            decision = provider.decide(context)
            if isinstance(decision, Reply):
                tried = [result for result in context.tool_results if result.tool != "correcao"]
                sources = [url for result in tried for url in result.sources]
                return Part(task, decision.text, not tried or any(not item.error for item in tried),
                            list(dict.fromkeys(sources)))
            allowed = isinstance(decision, ReadPage) or (
                isinstance(decision, Builtin) and decision.tool in TOOLS)
            if context.last_step or not allowed:
                raise Misstep("Um subagente só pesquisa, lê páginas, calcula e responde.")
            if stop.is_set():
                break  # a parada pode ter chegado durante a decisão: não gasta mais uma consulta
        except Misstep as exc:
            problem = str(exc)
            if context.last_step:
                break
            missteps += 1
            context.tool_results.append(correction(exc))
            continue
        except ProviderError as exc:
            problem = str(exc)
            break
        context.tool_results.append(run_tool(provider, decision, context))
    found = findings(context.tool_results)
    sources = [url for result in context.tool_results for url in result.sources]
    return Part(task, f"{problem}\n{found}".strip(), bool(found), list(dict.fromkeys(sources)))


def run_team(
    provider: LLMProvider, parent: ChatContext, tasks: Sequence[str], run_tool: RunTool,
    tick: Callable[[int], bool],
) -> list[Part]:
    """Roda as partes juntas. tick recebe quantas já terminaram: devolve False para fechar com o que
    já houver (acabou o saldo) e lança exceção para cancelar tudo."""
    if not tick(0):
        return [Part(task, "Não há créditos para dividir este trabalho.", False) for task in tasks]
    stop = Event()
    deadline = time.monotonic() + TIME_BUDGET_SECONDS
    pool = ThreadPoolExecutor(max_workers=len(tasks), thread_name_prefix="subagente")
    try:
        # O contexto copiado leva o registro de uso: as chamadas das threads entram na conta do turno.
        futures: list[Future[Part]] = [
            pool.submit(copy_context().run, work, provider, child_context(parent, task), run_tool, stop, deadline)
            for task in tasks
        ]
        pending = set(futures)
        while pending:
            _, pending = wait(pending, timeout=1, return_when=FIRST_COMPLETED)
            if not tick(len(futures) - len(pending)):
                stop.set()
    finally:
        stop.set()
        # Espera as chamadas em curso: o gasto delas precisa entrar na conta antes de o turno fechar.
        pool.shutdown(wait=True, cancel_futures=True)
    parts = []
    for task, future in zip(tasks, futures):
        try:
            parts.append(future.result())
        except Exception:  # noqa: BLE001 - uma parte quebrada não derruba as outras
            logger.exception("Subagente falhou")
            parts.append(Part(task, "Esta parte falhou.", False))
    return parts


def as_result(parts: Sequence[Part]) -> ToolResult:
    blocks = []
    for number, part in enumerate(parts, 1):
        status = "" if part.ok else " (não concluída: tente você mesmo ou avise a pessoa)"
        block = f"Parte {number}{status}: {part.task[:200]}\n{public_pages.shorten(part.text, PART_LIMIT)}"
        if part.sources:
            block += "\nFontes: " + "; ".join(part.sources[:8])
        blocks.append(block)
    return ToolResult(
        server="ZaiZai", tool="subagents", arguments={"tasks": [part.task for part in parts]},
        result="\n\n".join(blocks), error=not any(part.ok for part in parts),
        sources=list(dict.fromkeys(url for part in parts for url in part.sources)),
    )
