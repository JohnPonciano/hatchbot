"""Modo agente: o bot usa o próprio navegador sozinho, passo a passo, até cumprir o objetivo.

Cada passo é escolhido pela IA a partir do texto da página e dos elementos numerados. O card
`browse` no chat mostra os passos ao vivo; a pessoa pode assumir o controle (pausa) ou parar.
"""

import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import ValidationError

from . import browser, usage
from .actions import post
from .db import Connection, connect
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
    TypeText,
)

logger = logging.getLogger(__name__)

MAX_STEPS = 15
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
        while thought < MAX_STEPS:
            if self.wait_while_paused() == "stopped":
                return "stopped", ""
            raw = browser.agent_snapshot(job.bot_id)
            if raw.get("gone"):
                return "stopped", ""
            page = PageSnapshot.model_validate(raw)
            self.update(step="Pensando no próximo passo…")
            step = provider.browse_step(
                BrowseContext(
                    goal=job.goal,
                    bot=job.profile,
                    page=page,
                    done_steps=self.card["steps"][-12:],
                    step=thought,
                    max_steps=MAX_STEPS,
                )
            )
            thought += 1
            if isinstance(step, Finish):
                return "done", step.summary
            if isinstance(step, AskUser):
                return "ask", step.question
            outcome = self.act(step.model_dump(), describe(step, page))
            if outcome == "stopped":
                return "stopped", ""
        return "limit", (
            f"Usei {MAX_STEPS} passos e ainda não terminei. Abra o navegador para ver onde parei "
            "ou me peça para continuar."
        )

    def run(self) -> None:
        job = self.job
        status, text = "error", ""
        with usage.recording() as calls:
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
            try:
                self.update(status=status, step=None)
                with self.conn.transaction():
                    post(self.conn, job.conversation_id, text, job.profile.name)
                    usage.save(self.conn, job.company_id, job.user_id, job.conversation_bot_id, calls)
            except Exception:
                logger.exception("Não consegui salvar o fim do modo agente")


def start(job: AgentJob) -> None:
    def work() -> None:
        with connect() as conn:
            Run(job, conn).run()

    threading.Thread(target=work, name=f"agent-{job.bot_id}", daemon=True).start()
