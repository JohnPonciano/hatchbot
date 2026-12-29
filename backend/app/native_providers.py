import logging
import random
import re
import time
from dataclasses import dataclass, field
from typing import Literal

import httpx
from pydantic import ValidationError

from . import claims, python_sandbox
from .providers import (
    ALERT_PROMPT,
    prompt_json,
    BROWSE_PROMPT,
    DRAFT_PROMPT,
    FILE_PROMPT,
    FILE_TIMEOUT,
    MAX_OUTPUT,
    SYSTEM_PROMPT,
    TRIAGE_PROMPT,
    Alert,
    BrowseContext,
    BuiltinContext,
    BuiltinResult,
    BrowseStep,
    ChatCompletionsProvider,
    ChatContext,
    Decision,
    Draft,
    DraftContext,
    FileContent,
    FileContext,
    ImageInput,
    LLMProvider,
    Misstep,
    ProviderError,
    Triage,
    TriageContext,
    check_available,
    local_python,
    parse_alert,
    parse_decision,
    parse_draft,
    parse_file,
    parse_step,
    parse_triage,
    reply_json,
    visible_builtins,
)
from .retry import RetryableFailure, delay_for, retry_after_seconds, should_retry
from .usage import Timer, UsageEvent, rate_limits, read_tokens, record

logger = logging.getLogger(__name__)

NativeProviderName = Literal["openai", "gemini", "anthropic", "xai"]
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,159}")
BASE_URLS: dict[NativeProviderName, str] = {
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "anthropic": "https://api.anthropic.com/v1",
    "xai": "https://api.x.ai/v1",
}


def auth_headers(provider: NativeProviderName, api_key: str) -> dict[str, str]:
    if provider == "gemini":
        return {"x-goog-api-key": api_key}
    if provider == "anthropic":
        return {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
    return {"Authorization": f"Bearer {api_key}"}


def native_request(
    provider: NativeProviderName,
    api_key: str,
    path: str,
    body: dict | None = None,
    model: str | None = None,
    timeout: float = 15,
) -> dict:
    """Chama o provedor com retry de falha transitória. Com `model`, conta como uso e é medida."""
    attempt = 0
    while True:
        attempt += 1
        try:
            return _native_request_once(provider, api_key, path, body, model, timeout)
        except RetryableFailure as exc:
            if not should_retry(exc.status, attempt, emitted=False):
                if exc.unreachable:
                    raise ProviderError(
                        "Falha de conexão ou tempo limite com o provedor de IA.") from exc.cause
                hint = {
                    401: "Confira a chave da API.",
                    403: "Confira as permissões da chave e do projeto.",
                    404: "Confira o ID do modelo.",
                    429: "Confira a cota e os limites do provedor.",
                }.get(exc.status, "Confira a configuração do provedor.")
                raise ProviderError(
                    f"O provedor de IA retornou HTTP {exc.status}. {hint}") from exc.cause
            wait = delay_for(attempt, retry_after_seconds(exc.retry_after),
                             jitter=random.uniform(0, 0.3))
            logger.warning(
                "provedor %s falhou (%s); nova tentativa em %.1fs",
                provider, f"HTTP {exc.status}" if exc.status else "rede", wait)
            time.sleep(wait)


def _native_request_once(
    provider: NativeProviderName,
    api_key: str,
    path: str,
    body: dict | None = None,
    model: str | None = None,
    timeout: float = 15,
) -> dict:
    timer = Timer()
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False) as client:
            url = BASE_URLS[provider] + path
            headers = auth_headers(provider, api_key)
            response = (
                client.get(url, headers=headers)
                if body is None
                else client.post(url, headers=headers, json=body)
            )
            response.raise_for_status()
            payload = response.json()
            if model is not None:
                tokens = read_tokens(provider, payload)
                record(
                    UsageEvent(
                        provider,
                        model,
                        response.status_code,
                        timer.ms(),
                        limits=rate_limits(provider, response.headers),
                        **tokens.event_fields(),
                    )
                )
            if not isinstance(payload, dict):
                raise ProviderError(
                    "O provedor de IA retornou uma resposta fora do formato esperado."
                )
            return payload
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if model is not None:
            record(
                UsageEvent(
                    provider,
                    model,
                    status,
                    timer.ms(),
                    limits=rate_limits(provider, exc.response.headers),
                )
            )
        raise RetryableFailure(
            status, exc.response.headers.get("retry-after"), exc) from exc
    except (httpx.RequestError, httpx.InvalidURL) as exc:
        if model is not None:
            record(UsageEvent(provider, model, 599, timer.ms()))
        raise RetryableFailure(None, None, exc, unreachable=True) from exc
    except ValueError as exc:
        raise ProviderError(
            "O provedor de IA retornou uma resposta fora do formato esperado."
        ) from exc


@dataclass(frozen=True)
class NativeMessagesProvider:
    provider: Literal["gemini", "anthropic"]
    model: str
    api_key: str = field(repr=False)

    def complete(
        self, system: str, text: str, images: list[ImageInput] | None = None, kind: str = "decide"
    ) -> str:
        images = images or []
        timeout = FILE_TIMEOUT if kind == "file" else 15
        try:
            if self.provider == "gemini":
                parts: list[dict] = [{"text": text}] + [
                    {"inlineData": {"mimeType": image.mime, "data": image.data}}
                    for image in images
                ]
                response = native_request(
                    "gemini",
                    self.api_key,
                    f"/models/{self.model}:generateContent",
                    {
                        "systemInstruction": {"parts": [{"text": system}]},
                        "contents": [{"role": "user", "parts": parts}],
                        "generationConfig": {"responseMimeType": "application/json"},
                    },
                    model=self.model,
                    timeout=timeout,
                )
                answer = response["candidates"][0]["content"]["parts"]
                return "".join(
                    part["text"] for part in answer if "text" in part and not part.get("thought")
                )
            blocks: list[dict] = [
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": image.mime, "data": image.data},
                }
                for image in images
            ] + [{"type": "text", "text": text}]
            response = native_request(
                "anthropic",
                self.api_key,
                "/messages",
                {
                    "model": self.model,
                    "system": system,
                    "max_tokens": MAX_OUTPUT[kind] if kind in {"file", "sandbox_code"} else 1024,
                    "messages": [{"role": "user", "content": blocks if images else text}],
                },
                model=self.model,
                timeout=timeout,
            )
            return "".join(part["text"] for part in response["content"] if part["type"] == "text")
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ProviderError(
                "O provedor de IA retornou uma resposta fora do formato esperado."
            ) from exc

    def decide(self, context: ChatContext) -> Decision:
        local = python_sandbox.runtime() is not None
        context = context.model_copy(update={
            "builtin_tools": ["code_interpreter"] if local else [], "sandbox_python": local,
        })
        context = context.model_copy(update={"builtin_tools": visible_builtins(context)})
        text = self.complete(SYSTEM_PROMPT, prompt_json(context), context.images)
        try:
            return check_available(context, parse_decision(text))
        except (ValueError, ValidationError) as exc:
            raise Misstep(
                "O provedor de IA retornou uma resposta fora do formato esperado."
            ) from exc

    def browse_step(self, context: BrowseContext) -> BrowseStep:
        text = self.complete(BROWSE_PROMPT, prompt_json(context))
        try:
            return parse_step(text)
        except (ValueError, ValidationError) as exc:
            raise ProviderError("A IA respondeu um passo de navegação inválido.") from exc

    def draft_reply(self, context: DraftContext) -> Draft:
        return claims.checked(context, lambda extra: parse_draft(self.complete(DRAFT_PROMPT, reply_json(context) + extra)))

    def triage(self, context: TriageContext) -> Triage:
        return parse_triage(self.complete(TRIAGE_PROMPT, prompt_json(context)))

    def alert(self, context: TriageContext) -> Alert:
        return claims.checked(context, lambda extra: parse_alert(self.complete(ALERT_PROMPT, reply_json(context) + extra)))

    def run_builtin(self, context: BuiltinContext) -> BuiltinResult:
        if context.tool == "code_interpreter" and python_sandbox.runtime():
            return local_python(
                context, lambda system, text: self.complete(system, text, kind="sandbox_code"),
            )
        raise ProviderError("Essa ferramenta não está disponível neste provedor de IA.")

    def write_file(self, context: FileContext) -> FileContent:
        text = self.complete(FILE_PROMPT, prompt_json(context), kind="file")
        try:
            return parse_file(text)
        except (ValueError, ValidationError) as exc:
            raise ProviderError("A IA devolveu o conteúdo do arquivo fora do formato.") from exc


def native_provider(provider: NativeProviderName, model: str, key: str) -> LLMProvider:
    if provider == "gemini" or provider == "anthropic":
        return NativeMessagesProvider(provider, model, key)
    return ChatCompletionsProvider(BASE_URLS[provider], model, key, provider, native_tools=True)


def list_models(provider: NativeProviderName, key: str) -> list[str]:
    response = native_request(provider, key, "/models")
    entries = response.get("models" if provider == "gemini" else "data", [])
    if not isinstance(entries, list):
        raise ProviderError("O provedor retornou uma lista de modelos inválida.")
    models: set[str] = set()
    for item in entries:
        if not isinstance(item, dict):
            continue
        if provider == "gemini":
            methods = item.get("supportedGenerationMethods")
            if not isinstance(methods, list) or "generateContent" not in methods:
                continue
            model_id = item.get("name")
            if isinstance(model_id, str):
                model_id = model_id.removeprefix("models/")
        else:
            model_id = item.get("id")
        if isinstance(model_id, str) and MODEL_ID.fullmatch(model_id):
            models.add(model_id)
    return sorted(models)
