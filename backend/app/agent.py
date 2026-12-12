"""Modo agente: o bot usa o próprio navegador sozinho, passo a passo, até cumprir o objetivo.

Cada passo é escolhido pela IA a partir do texto da página e dos elementos numerados. O card
`browse` no chat mostra os passos ao vivo; a pessoa pode assumir o controle (pausa) ou parar.
"""

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import ValidationError

import re
from decimal import Decimal

from . import browser, credits, usage
from .actions import post
from .db import Connection
from .providers import (
    AskUser,
    BotProfile,
    BrowseContext,
    BrowseStep,
    Click,
    Finish,
    GoTo,
    LLMProvider,
    PageSnapshot,
    Press,
    ProviderError,
    Scroll,
    ToolResult,
    TypeText,
    VisitedPage,
)

logger = logging.getLogger(__name__)

MAX_STEPS = 15
MAX_VISITED_PAGES = 6
# Passos seguidos que a IA pode errar antes de desistir e pedir ajuda.
MAX_MISSES = 3
# Quanto tempo o agente espera a pessoa devolver o controle antes de desistir.
PAUSE_LIMIT = 15 * 60
PAUSE_POLL = 1.5


@dataclass(frozen=True)
class AgentJob:
    company_id: UUID
    user_id: UUID
    conversation_id: UUID
    # Dono da conversa (None = chat da ZaiZai); usado para avisar o chat certo.
    conversation_bot_id: UUID | None
    bot_id: UUID
    profile: BotProfile
    goal: str
    start_url: str | None
    card_id: int
    provider_factory: Callable[[], LLMProvider]
    tier: credits.Tier = "equilibrado"
    # Chave própria ou IA local: não desconta créditos, só registra no extrato.
    byok: bool = False


def card_payload(job: AgentJob) -> dict[str, Any]:
    return {
        "bot_id": str(job.bot_id),
        "bot_name": job.profile.name,
        "goal": job.goal,
        "status": "running",
        "step": "Abrindo o navegador…",
        "steps": [],
    }


def host_of(url: str) -> str:
    try:
        return urlsplit(url).hostname or url
    except ValueError:
        return url


SEND_WORDS = re.compile(
    r"\b(enviar|envie|send|publicar|postar|post|compartilhar|share|responder)\b", re.IGNORECASE
)


def sends(step: BrowseStep, page: PageSnapshot) -> bool:
    """Passo que enviaria uma mensagem: Enter, submit ou clique num botão de enviar."""
    if isinstance(step, TypeText):
        return step.submit
    if isinstance(step, Press):
        return step.key.split("+")[-1] in {"Enter", "NumpadEnter"}
    if isinstance(step, Click):
        label = next((e.label for e in page.elements if e.index == step.index), "")
        return bool(SEND_WORDS.search(label))
    return False


def describe(step: BrowseStep, page: PageSnapshot) -> str:
    labels = {element.index: element.label for element in page.elements}
    if isinstance(step, GoTo):
        return f"Abrindo {host_of(step.url)}"
    if isinstance(step, Click):
        label = labels.get(step.index) or f"elemento {step.index}"
        return f"Clicando em “{label[:60]}”"
    if isinstance(step, TypeText):
        text = step.text if len(step.text) <= 40 else step.text[:40] + "…"
        return f"Escrevendo “{text}”" + (" e enviando" if step.submit else "")
    if isinstance(step, Scroll):
        return "Rolando a página" + (" para cima" if step.direction == "up" else "")
    if isinstance(step, Press):
        return f"Apertando {step.key}"
    return "Esperando a página carregar"


class Run:
    def __init__(self, job: AgentJob, conn: Connection) -> None:
        self.job = job
        self.conn = conn
        self.card = card_payload(job)
        self.started = False
        self.visited: dict[str, VisitedPage] = {}
        self.meter = credits.Meter(conn, job.company_id, job.user_id, job.byok)
        self.calls: list[usage.UsageEvent] = []
        self.spent = Decimal(0)

    def update(self, **changes: Any) -> None:
        self.card.update(changes)
        with self.conn.transaction():
            self.conn.execute(
                "UPDATE messages SET payload = %s WHERE id = %s",
                (Jsonb(self.card), self.job.card_id),
            )
            self.conn.execute(
                "SELECT pg_notify('dot_events', %s)",
                (
                    json.dumps(
                        {
                            "type": "message",
                            "user_id": str(self.job.user_id),
                            "bot_id": str(self.job.conversation_bot_id)
                            if self.job.conversation_bot_id
                            else None,
                            "kind": "browse",
                        }
                    ),
                ),
            )

    def wait_while_paused(self) -> str | None:
        """None quando o bot pode seguir; 'stopped' quando a pessoa parou ou sumiu."""
        paused_since: float | None = None
        while True:
            state = browser.agent_state(self.job.bot_id)
            if state.get("gone") or state.get("stopped"):
                return "stopped"
            if not state.get("paused"):
                if paused_since is not None:
                    self.update(status="running", step="Voltando ao trabalho…")
                return None
            if paused_since is None:
                paused_since = time.monotonic()
                self.update(status="paused", step="Você assumiu o controle")
            elif time.monotonic() - paused_since > PAUSE_LIMIT:
                return "stopped"
            time.sleep(PAUSE_POLL)

    def act(self, step: dict[str, Any], label: str) -> str | None:
        """Executa um passo; devolve 'stopped', 'paused' ou None."""
        self.update(step=label)
        result = browser.agent_act(self.job.bot_id, step, label)
        if result.get("stopped") or result.get("gone"):
            return "stopped"
        if result.get("paused"):
            return "paused"
        error = result.get("error")
        steps = [*self.card["steps"], label + (f" ({error})" if error else "")]
        self.update(steps=steps[-20:])
        return None

    def drive(self) -> tuple[str, str]:
        job = self.job
        browser.agent_start(job.bot_id, job.profile.name, job.goal)
        self.started = True
        provider = job.provider_factory()
        if job.start_url and self.act(
            {"do": "navigate", "url": job.start_url}, f"Abrindo {host_of(job.start_url)}"
        ) == "stopped":
            return "stopped", ""
        thought = 0
        misses = 0
        while thought < MAX_STEPS:
            if self.wait_while_paused() == "stopped":
                return "stopped", ""
            raw = browser.agent_snapshot(job.bot_id)
            if raw.get("gone"):
                return "stopped", ""
            page = PageSnapshot.model_validate(raw)
            prior_pages = [item for url, item in self.visited.items() if url != page.url]
            if page.url.startswith(("https://", "http://")):
                self.visited.pop(page.url, None)
                self.visited[page.url] = VisitedPage(url=page.url, title=page.title, text=page.text[:1500])
                if len(self.visited) > MAX_VISITED_PAGES:
                    del self.visited[next(iter(self.visited))]
            cap = self.meter.snapshot().agent_task_cap
            remaining = None if job.byok else Decimal(cap) - self.spent
            self.update(step="Pensando no próximo passo…")
            try:
                with self.meter.reserve(job.tier, maximum=remaining) as plan:
                    if plan.econ:
                        return "limit", (
                            f"Parei de usar o navegador: {plan.reason}. O modo agente volta quando o "
                            "limite renovar ou quando um admin comprar créditos extras em Uso."
                        )
                    mark = len(self.calls)
                    try:
                        step = provider.browse_step(
                            BrowseContext(
                                goal=job.goal,
                                bot=job.profile,
                                page=page,
                                done_steps=self.card["steps"][-8:],
                                step=thought,
                                max_steps=MAX_STEPS,
                                visited_pages=prior_pages,
                            )
                        )
                        misses = 0
                    except ProviderError as exc:
                        # Um passo quebrado (ou a API engasgou) não derruba a tarefa: tenta de novo.
                        misses += 1
                        if misses >= MAX_MISSES:
                            raise
                        logger.warning("Passo do modo agente falhou (%s/%s): %s", misses, MAX_MISSES, exc)
                        step = None
                    thought += 1
                    spent = credits.credits_for(job.tier, self.calls[mark:], credits.TYPICAL_STEP)
                    self.spent += self.meter.charge(plan, spent, job.bot_id, "agent")
            except credits.LimitReached as exc:
                return "limit", str(exc)
            if step is None:
                self.update(step="Relendo a página…")
                continue
            if isinstance(step, Finish):
                return "done", step.summary
            if isinstance(step, AskUser):
                return "ask", step.question
            if isinstance(step, TypeText):
                return "ask", (
                    f"Preparei este rascunho. Confira antes de usar no navegador:\n\n{step.text}"
                )
            if sends(step, page) or isinstance(step, Press) or (
                isinstance(step, Click)
                and not any(element.index == step.index and element.tag == "a"
                            for element in page.elements)
            ):
                return "ask", "Esta etapa precisa da sua ação. Abra o navegador para continuar."
            outcome = self.act(step.model_dump(), describe(step, page))
            if outcome == "stopped":
                return "stopped", ""
            if not job.byok and self.spent >= cap:
                return "limit", (
                    f"Cheguei no teto de {cap} créditos desta tarefa e parei para não gastar "
                    "demais. Abra o navegador para ver onde parei ou me peça para continuar."
                )
        return "limit", (
            f"Usei {MAX_STEPS} passos e ainda não terminei. Abra o navegador para ver onde parei "
            "ou me peça para continuar."
        )

    def run(self, job_id: int, *, resume: bool = False) -> ToolResult | None:
        job = self.job
        status, text = "error", ""
        with usage.recording() as calls:
            self.calls = calls
            try:
                status, text = self.drive()
            except (ProviderError, browser.BrowserUnavailable) as exc:
                status, text = "error", str(exc)
            except ValidationError:
                logger.exception("Página ilegível para o modo agente")
                status, text = "error", "Não consegui ler essa página."
            except Exception:
                logger.exception("Falha no modo agente")
                status, text = "error", "Algo deu errado enquanto eu usava o navegador."
            finally:
                # Se outro trabalho já usava o navegador, ele continua; só encerra o próprio.
                if self.started:
                    browser.agent_finish(job.bot_id)
            if status == "stopped":
                text = "Parei de usar o navegador, como você pediu."
            with self.conn.transaction():
                self.update(status=status, step=None)
                usage.save(self.conn, job.company_id, job.user_id, job.conversation_bot_id, calls)
                if resume and status == "done":
                    result = ToolResult(
                        server="ZaiZai", tool="browse", result=text,
                        arguments={"goal": self.job.goal, "url": self.job.start_url},
                        sources=list(self.visited),
                    )
                    self.conn.execute(
                        "UPDATE agent_jobs SET payload = payload || %s WHERE id = %s",
                        (Jsonb({"result": result.model_dump(mode="json")}), job_id),
                    )
                    return result
                post(self.conn, job.conversation_id, text, job.profile.name)
                self.conn.execute("UPDATE agent_jobs SET state = 'finished', payload = NULL WHERE id = %s", (job_id,))
        return None
