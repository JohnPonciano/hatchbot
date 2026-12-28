"""IA reserva: um segundo provedor para quando o principal cai.

Entra só em falha de rede, prazo estourado ou erro 5xx, uma vez por chamada, e nunca depois que a
resposta já começou a aparecer. Vale para a IA do servidor. Quem usa a própria chave ou uma IA local
não passa por aqui: os dados dessa pessoa não podem ir para um provedor que ela não escolheu.
"""

import logging
import os
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from .retry import RetryableFailure
from .usage import RESERVE

if TYPE_CHECKING:
    from .providers import ChatCompletionsProvider

logger = logging.getLogger(__name__)
TIERS = ("equilibrado", "avancado", "rapido")
# Opções que só o Model Studio entende.
ONLY_MAIN = frozenset({"enable_thinking", "enable_search", "search_options"})


def settings(tier: str) -> tuple[str, str, str] | None:
    """Endereço, modelo do nível e chave. Nível sem modelo próprio usa o que estiver configurado."""
    url = os.getenv("LLM_FALLBACK_BASE_URL", "").strip()
    models = {name: os.getenv(f"LLM_FALLBACK_MODEL_{name.upper()}", "").strip() for name in TIERS}
    model = models.get(tier) or next(filter(None, models.values()), "")
    if not url or not model:
        return None
    try:
        parts = urlsplit(url)
        valid = parts.scheme in {"http", "https"} and parts.hostname and not (
            parts.username or parts.password or parts.query or parts.fragment)
    except ValueError:
        valid = False
    if not valid:
        logger.warning("LLM_FALLBACK_BASE_URL inválida: a IA reserva está desligada.")
        return None
    return url, model, os.getenv("LLM_FALLBACK_API_KEY", "").strip()


def reserve(tier: str) -> "ChatCompletionsProvider | None":
    from .providers import ChatCompletionsProvider

    found = settings(tier)
    return ChatCompletionsProvider(*found, label=RESERVE) if found else None


def check() -> dict[str, Any]:
    """Uma pergunta curta direto para a reserva, sem esperar a principal cair."""
    provider = reserve("equilibrado")
    if provider is None:
        return {"ok": False, "detail": "Falta configurar LLM_FALLBACK_BASE_URL e um LLM_FALLBACK_MODEL no servidor."}
    started = time.monotonic()
    try:
        text = provider.complete("Responda só com a palavra ok.", "Teste da IA reserva.")
    except Exception as failure:  # noqa: BLE001 - qualquer falha é o resultado do teste
        logger.warning("Teste da IA reserva falhou: %s", type(failure).__name__)
        return {"ok": False, "detail": "A IA reserva não respondeu. Confira o endereço, a chave e o modelo."}
    seconds = time.monotonic() - started
    return {"ok": bool(text.strip()), "detail": f"A IA reserva respondeu em {seconds:.1f}".replace(".", ",") + " s."}


def answer(
    backup: "ChatCompletionsProvider | None", failure: RetryableFailure, path: str,
    body: dict[str, Any], timeout: float, emit: Callable[[str], None] | None,
) -> dict[str, Any] | None:
    """A resposta da IA reserva, ou None para seguir com o provedor principal."""
    from .providers import ProviderError, thinking_off

    down = failure.status is None or failure.status >= 500
    # Busca com fontes depende do provedor principal: a reserva responderia sem pesquisar.
    if backup is None or not down or path != "/chat/completions" or "search_options" in body:
        return None
    translated = {key: value for key, value in body.items() if key not in ONLY_MAIN}
    translated |= {"model": backup.model, **thinking_off(backup.base_url)}
    logger.warning("provedor principal falhou (%s); usando a IA reserva", failure.status or "rede")
    try:
        payload = backup._request_once(path, translated, timeout, emit=emit)
        payload["choices"][0]["message"]
    except (RetryableFailure, ProviderError, LookupError, TypeError) as exc:
        logger.warning("a IA reserva também falhou: %s", type(exc).__name__)
        return None
    return payload
