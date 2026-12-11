"""IA rodando na infraestrutura do cliente: Ollama e LM Studio.

Os dois falam a API de chat da OpenAI. O endereço vem só da configuração do servidor
(OLLAMA_URL, LMSTUDIO_URL), nunca do usuário: assim ninguém usa o Zaizai para fazer
requisições à rede interna.
"""

import os
import re
from typing import Literal
from urllib.parse import urlsplit

import httpx

from .free_chat import ChatModel
from .providers import ChatCompletionsProvider, LLMProvider, ProviderError

LocalProviderName = Literal["ollama", "lmstudio"]
# Ollama usa nomes como "llama3.2:3b" ou "hf.co/org/modelo"; o ID só vai no corpo JSON.
LOCAL_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@-]{0,159}")
LOCAL_PROVIDERS: tuple[LocalProviderName, ...] = ("ollama", "lmstudio")
LABELS: dict[LocalProviderName, str] = {"ollama": "Ollama", "lmstudio": "LM Studio"}
DEFAULT_URLS: dict[LocalProviderName, str] = {
    "ollama": "http://host.docker.internal:11434/v1",
    "lmstudio": "http://host.docker.internal:1234/v1",
}
ENV_KEYS: dict[LocalProviderName, str] = {"ollama": "OLLAMA_URL", "lmstudio": "LMSTUDIO_URL"}
# Modelos locais rodam em CPU/GPU do cliente e podem demorar bem mais que uma API.
GENERATION_TIMEOUT = float(os.getenv("LOCAL_LLM_TIMEOUT", "120"))


def is_local(provider: str) -> bool:
    return provider in LOCAL_PROVIDERS


def base_url(provider: LocalProviderName) -> str:
    url = os.getenv(ENV_KEYS[provider], "").strip() or DEFAULT_URLS[provider]
    try:
        parts = urlsplit(url)
        valid = (
            parts.scheme in {"http", "https"}
            and bool(parts.hostname)
            and not parts.username
            and not parts.password
            and not parts.query
            and not parts.fragment
        )
    except ValueError:
        valid = False
    if not valid:
        raise ProviderError(
            f"Configure {ENV_KEYS[provider]} com a URL da API do {LABELS[provider]}."
        )
    return url.rstrip("/")


def unreachable_message(provider: LocalProviderName) -> str:
    return (
        f"Não consegui falar com o {LABELS[provider]} em {base_url(provider)}. "
        "Confira se ele está aberto, com o servidor ligado e aceitando conexões da rede "
        f"(no Ollama, OLLAMA_HOST=0.0.0.0), ou ajuste {ENV_KEYS[provider]} no servidor."
    )


def local_provider(provider: LocalProviderName, model: str) -> LLMProvider:
    return ChatCompletionsProvider(
        base_url(provider),
        model,
        "",
        provider,
        timeout=GENERATION_TIMEOUT,
        unreachable=unreachable_message(provider),
    )


def local_chat_model(provider: LocalProviderName, model: str) -> ChatModel:
    """Conversa livre com streaming no Ollama/LM Studio."""
    from .chat_models import OpenAIChatModel

    return OpenAIChatModel(
        base_url(provider),
        model,
        "",
        provider,
        timeout=GENERATION_TIMEOUT,
        unreachable=unreachable_message(provider),
        stream_options=False,
    )


def list_local_models(provider: LocalProviderName) -> list[str]:
    try:
        with httpx.Client(timeout=8, follow_redirects=False, trust_env=False) as client:
            response = client.get(f"{base_url(provider)}/models")
            response.raise_for_status()
            body = response.json()
    except httpx.HTTPStatusError as exc:
        raise ProviderError(
            f"O {LABELS[provider]} retornou HTTP {exc.response.status_code} ao listar modelos."
        ) from exc
    except (httpx.RequestError, httpx.InvalidURL) as exc:
        raise ProviderError(unreachable_message(provider)) from exc
    except ValueError as exc:
        raise ProviderError(
            f"O {LABELS[provider]} retornou uma lista de modelos inválida."
        ) from exc
    entries = body.get("data") if isinstance(body, dict) else None
    if not isinstance(entries, list):
        raise ProviderError(f"O {LABELS[provider]} retornou uma lista de modelos inválida.")
    return sorted(
        {
            item["id"]
            for item in entries
            if isinstance(item, dict)
            and isinstance(item.get("id"), str)
            and LOCAL_MODEL_ID.fullmatch(item["id"])
        }
    )
