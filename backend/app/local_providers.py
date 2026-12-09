"""API de chat compatível com OpenAI para Ollama e LM Studio."""

import os
import re
from ipaddress import IPv4Address, IPv4Network
from typing import Literal
from urllib.parse import urlsplit

import httpx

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
# Valor antigo da opção "Ollama no Docker do ZaiZai", que saiu: o ZaiZai só se conecta a um Ollama já rodando.
LEGACY_DOCKER_ENDPOINT = "docker"
LEGACY_DOCKER_URL = "http://ollama:11434/v1"
LEGACY_DOCKER_MESSAGE = (
    "O Ollama não roda mais dentro do ZaiZai. Em Integrações, escolha onde o seu Ollama está "
    "rodando (configuração do servidor ou outro computador) e salve de novo."
)
LAN_NETWORKS = tuple(IPv4Network(network) for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))

# Modelos locais rodam em CPU/GPU do cliente e podem demorar bem mais que uma API.
GENERATION_TIMEOUT = float(os.getenv("LOCAL_LLM_TIMEOUT", "120"))


def is_local(provider: str) -> bool:
    return provider in LOCAL_PROVIDERS


def lan_url(provider: LocalProviderName, url: str) -> str:
    """Endereços digitados no app precisam estar na lista de IPs do operador do servidor."""
    try:
        if any(ord(char) < 33 for char in url):
            raise ValueError
        parts = urlsplit(url)
        host = IPv4Address(parts.hostname or "")
        port = parts.port
        if (
            parts.scheme not in {"http", "https"} or parts.username is not None
            or parts.password is not None or parts.query or parts.fragment
            or parts.path not in {"", "/", "/v1", "/v1/"}
            or not any(host in network for network in LAN_NETWORKS)
            or (port is not None and not 1024 <= port <= 65535)
        ):
            raise ValueError
    except ValueError as exc:
        raise ProviderError("Informe uma URL HTTP ou HTTPS com o IP privado do computador e o caminho /v1.") from exc
    allowed = {address.strip() for address in os.getenv("LOCAL_LLM_ALLOWED_HOSTS", "").split(",")}
    if str(host) not in allowed:
        raise ProviderError(
            "Este IP precisa ser incluído em LOCAL_LLM_ALLOWED_HOSTS na configuração do servidor."
        )
    port = port or (11434 if provider == "ollama" else 1234)
    return f"{parts.scheme}://{host}:{port}/v1"


def base_url(provider: LocalProviderName, endpoint: str | None = None) -> str:
    if endpoint == LEGACY_DOCKER_ENDPOINT:
        raise ProviderError(LEGACY_DOCKER_MESSAGE)
    if endpoint:
        return lan_url(provider, endpoint)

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
    if url.rstrip("/") == LEGACY_DOCKER_URL:
        raise ProviderError(
            f"O Ollama não roda mais dentro do ZaiZai. Ajuste {ENV_KEYS[provider]} no servidor "
            "para o endereço de um Ollama já instalado."
        )
    return url.rstrip("/")


def unreachable_message(provider: LocalProviderName, url: str) -> str:
    return (
        f"Não consegui falar com o {LABELS[provider]} em {url}. "
        "Confira se o servidor está ligado e aceitando conexões da rede "
        f"(no Ollama, OLLAMA_HOST=0.0.0.0), ou ajuste {ENV_KEYS[provider]} no servidor."
    )


def local_provider(
    provider: LocalProviderName, model: str, endpoint: str | None = None, key: str = ""
) -> LLMProvider:
    url = base_url(provider, endpoint)
    return ChatCompletionsProvider(
        url,
        model,
        key,
        provider,
        timeout=GENERATION_TIMEOUT,
        unreachable=unreachable_message(provider, url),
        json_mode=provider == "ollama",
        lenient=True,
    )


def list_local_models(
    provider: LocalProviderName, endpoint: str | None = None, key: str = ""
) -> list[str]:
    url = base_url(provider, endpoint)
    try:
        with httpx.Client(timeout=8, follow_redirects=False, trust_env=False) as client:
            response = client.get(
                f"{url}/models", headers={"Authorization": f"Bearer {key}"} if key else None
            )
            response.raise_for_status()
            body = response.json()
    except httpx.HTTPStatusError as exc:
        hint = " Confira a chave da API." if exc.response.status_code in {401, 403} else ""
        raise ProviderError(
            f"O {LABELS[provider]} retornou HTTP {exc.response.status_code} ao listar modelos.{hint}"
        ) from exc
    except (httpx.RequestError, httpx.InvalidURL) as exc:
        raise ProviderError(unreachable_message(provider, url)) from exc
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
