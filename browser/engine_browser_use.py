"""Motor de navegação opcional baseado em browser-use (MIT).

Em vez de manter snapshot/act/loop na mão, delegamos percepção (DOM + AXTree + shadow DOM +
iframes + oclusão) e execução ao browser-use, que já resolve renderização, retry e login.
Por cima mantemos o que é nosso: aprovação de envio/ação irreversível, créditos/tiers e os
cards no chat. Ativado por BROWSER_ENGINE=browser-use; o legado continua o padrão.

O browser-use conecta por CDP ao MESMO Chromium persistente do bot (o painel continua
assistindo pela mesma sessão), então login/cookies são compartilhados com a tela ao vivo.

Segurança: leitura/navegação são autônomas (click, scroll, navigate, extract, search,
screenshot). Escrita/envio/arquivos/JS arbitrário ficam excluídos do controller e exigem a
pessoa pelo fluxo de aprovação existente.
"""

from __future__ import annotations

import contextlib
import logging
import os
from typing import Any

# Produto privado: nada de telemetria saindo da máquina.
os.environ.setdefault("ANONYMIZED_TELEMETRY", "false")

logger = logging.getLogger("browser.engine")

# Ações que escrevem/enviam/mexem em arquivo ou rodam JS: nunca autônomas.
BLOCKED_ACTIONS = ("input", "send_keys", "upload_file", "write_file", "replace_file", "evaluate")


def enabled() -> bool:
    return os.getenv("BROWSER_ENGINE", "legacy").strip().lower() == "browser-use"


class EngineError(Exception):
    pass


class BrowserUseEngine:
    """Um trabalho de navegação rodado pelo agente do browser-use, com nossa segurança."""

    def __init__(self, cdp_url: str, goal: str, model: str, base_url: str, api_key: str) -> None:
        self.cdp_url = cdp_url
        self.goal = goal
        self.model = model
        self.base_url = base_url
        self.api_key = api_key
        self.steps: list[str] = []
        self._session: Any = None
        self._agent: Any = None

    def _on_step(self, browser_state: Any, agent_output: Any, step_info: Any) -> None:
        actions = getattr(agent_output, "action", None) or []
        for action in actions:
            name = type(action).__name__
            self.steps.append(name)
        logger.info("browser-use passo: %s", [type(a).__name__ for a in actions])

    async def __aenter__(self) -> "BrowserUseEngine":
        try:
            from browser_use import Agent, BrowserSession, Controller
            from browser_use.llm import ChatOpenAI
        except ImportError as exc:  # pragma: no cover - dependência opcional
            raise EngineError("browser-use não instalado neste serviço.") from exc

        self._session = BrowserSession(cdp_url=self.cdp_url)
        await self._session.start()

        controller = Controller()
        for name in BLOCKED_ACTIONS:
            with contextlib.suppress(Exception):
                controller.exclude_action(name)

        llm = ChatOpenAI(model=self.model, base_url=self.base_url, api_key=self.api_key)
        self._agent = Agent(
            task=self.goal,
            llm=llm,
            browser_session=self._session,
            controller=controller,
            use_vision=True,
            max_actions_per_step=4,
            register_new_step_callback=self._on_step,
        )
        return self

    async def run(self) -> str:
        if self._agent is None:
            raise EngineError("engine não iniciada")
        history = await self._agent.run()
        final = history.final_result() if hasattr(history, "final_result") else None
        return final or "Concluí a navegação."

    async def __aexit__(self, *exc: Any) -> None:
        if self._session is not None:
            with contextlib.suppress(Exception):
                await self._session.stop()
