"""Adaptadores de streaming para a conversa livre.

Recebem mensagens e ferramentas no formato neutro (estilo OpenAI) e convertem
para o protocolo de cada provedor. Uso, erros e cabeçalhos de rate limit seguem
o mesmo padrão de `providers.py`.
"""

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx

from .free_chat import ChatModel, ModelEvent, TextDelta, ToolUse
from .providers import ProviderError, server_endpoint
from .usage import Timer, UsageEvent, rate_limits, record, token_counts

READ_TIMEOUT = 120.0
FORMAT_ERROR = "O provedor de IA retornou uma resposta fora do formato esperado."
UNREACHABLE = "Falha de conexão ou tempo limite com o provedor de IA."


def _timeout(read: float) -> httpx.Timeout:
    return httpx.Timeout(connect=10.0, read=read, write=30.0, pool=10.0)


def _sse(response: httpx.Response) -> Iterator[dict]:
    for line in response.iter_lines():
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            return
        try:
            chunk = json.loads(payload)
        except ValueError as exc:
            raise ProviderError(FORMAT_ERROR) from exc
        if isinstance(chunk, dict):
            yield chunk


def _status_error(exc: httpx.HTTPStatusError, label: str, model: str, timer: Timer) -> ProviderError:
    status = exc.response.status_code
    record(
        UsageEvent(
            label,
            model,
            status,
            timer.ms(),
            limits=rate_limits(label, exc.response.headers),
        )
    )
    hint = {
        401: " Confira a chave da API.",
        403: " Confira as permissões da chave e do projeto.",
        404: " Confira o ID do modelo.",
        429: " Confira a cota e os limites do provedor.",
    }.get(status, "")
    return ProviderError(f"O provedor de IA retornou HTTP {status}.{hint}")


def _parse_args(raw: str) -> dict:
    try:
        value = json.loads(raw or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


@dataclass(frozen=True)
class OpenAIChatModel:
    """OpenAI, xAI (Grok), DashScope compatible-mode, Ollama e LM Studio."""

    base_url: str
    model: str
    api_key: str = field(repr=False)
    label: str = "openai_compatible"
    timeout: float = READ_TIMEOUT
    unreachable: str = UNREACHABLE
    stream_options: bool = True

    def stream(self, messages: list[dict], tools: list[dict]) -> Iterator[ModelEvent]:
        timer = Timer()
        body: dict[str, Any] = {"model": self.model, "messages": messages, "stream": True}
        if tools:
            body["tools"] = tools
        if self.stream_options:
            body["stream_options"] = {"include_usage": True}
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        try:
            with httpx.Client(
                timeout=_timeout(self.timeout), follow_redirects=False, trust_env=False
            ) as client:
                with client.stream(
                    "POST",
                    f"{self.base_url.rstrip('/')}/chat/completions",
                    headers=headers,
                    json=body,
                ) as response:
                    response.raise_for_status()
                    usage_chunk: dict | None = None
                    calls: dict[int, dict[str, str]] = {}
                    for chunk in _sse(response):
                        if isinstance(chunk.get("usage"), dict):
                            usage_chunk = chunk
                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        content = delta.get("content")
                        if isinstance(content, str) and content:
                            yield TextDelta(content)
                        for fragment in delta.get("tool_calls") or []:
                            entry = calls.setdefault(
                                fragment.get("index", 0), {"id": "", "name": "", "arguments": ""}
                            )
                            if fragment.get("id"):
                                entry["id"] = fragment["id"]
                            function = fragment.get("function") or {}
                            if function.get("name"):
                                entry["name"] += function["name"]
                            if function.get("arguments"):
                                entry["arguments"] += function["arguments"]
                    tokens_in, tokens_out = token_counts(self.label, usage_chunk)
                    record(
                        UsageEvent(
                            self.label,
                            self.model,
                            response.status_code,
                            timer.ms(),
                            tokens_in,
                            tokens_out,
                            rate_limits(self.label, response.headers),
                        )
                    )
                    for index in sorted(calls):
                        entry = calls[index]
                        if entry["name"]:
                            yield ToolUse(
                                entry["id"] or f"call_{index}", entry["name"], entry["arguments"]
                            )
        except httpx.HTTPStatusError as exc:
            raise _status_error(exc, self.label, self.model, timer) from exc
        except (httpx.RequestError, httpx.InvalidURL) as exc:
            record(UsageEvent(self.label, self.model, 599, timer.ms()))
            raise ProviderError(self.unreachable) from exc


@dataclass(frozen=True)
class AnthropicChatModel:
    model: str
    api_key: str = field(repr=False)
    label: str = "anthropic"
    timeout: float = READ_TIMEOUT

    def stream(self, messages: list[dict], tools: list[dict]) -> Iterator[ModelEvent]:
        timer = Timer()
        system = "\n".join(m["content"] for m in messages if m["role"] == "system")
        converted: list[dict] = []

        def push(role: str, block: dict) -> None:
            if converted and converted[-1]["role"] == role:
                converted[-1]["content"].append(block)
            else:
                converted.append({"role": role, "content": [block]})

        for message in messages:
            role = message["role"]
            if role == "system":
                continue
            if role == "user":
                push("user", {"type": "text", "text": message["content"]})
            elif role == "assistant":
                if message.get("content"):
                    push("assistant", {"type": "text", "text": message["content"]})
                for call in message.get("tool_calls") or []:
                    function = call["function"]
                    push(
                        "assistant",
                        {
                            "type": "tool_use",
                            "id": call["id"],
                            "name": function["name"],
                            "input": _parse_args(function["arguments"]),
                        },
                    )
            elif role == "tool":
                push(
                    "user",
                    {
                        "type": "tool_result",
                        "tool_use_id": message["tool_call_id"],
                        "content": message["content"],
                    },
                )
        body: dict[str, Any] = {
            "model": self.model,
            "max_tokens": 4096,
            "stream": True,
            "messages": converted,
        }
        if system:
            body["system"] = system
        if tools:
            body["tools"] = [
                {
                    "name": tool["function"]["name"],
                    "description": tool["function"]["description"],
                    "input_schema": tool["function"]["parameters"],
                }
                for tool in tools
            ]
        tokens_in = tokens_out = 0
        try:
            with httpx.Client(
                timeout=_timeout(self.timeout), follow_redirects=False, trust_env=False
            ) as client:
                with client.stream(
                    "POST",
                    "https://api.anthropic.com/v1/messages",
                    headers={
                        "x-api-key": self.api_key,
                        "anthropic-version": "2023-06-01",
                    },
                    json=body,
                ) as response:
                    response.raise_for_status()
                    blocks: dict[int, dict[str, str]] = {}
                    for chunk in _sse(response):
                        kind = chunk.get("type")
                        if kind == "content_block_start":
                            block = chunk.get("content_block") or {}
                            if block.get("type") == "tool_use":
                                blocks[chunk.get("index", 0)] = {
                                    "id": block.get("id", ""),
                                    "name": block.get("name", ""),
                                    "arguments": "",
                                }
                        elif kind == "content_block_delta":
                            delta = chunk.get("delta") or {}
                            if delta.get("type") == "text_delta" and delta.get("text"):
                                yield TextDelta(delta["text"])
                            elif delta.get("type") == "input_json_delta":
                                entry = blocks.get(chunk.get("index", 0))
                                if entry is not None:
                                    entry["arguments"] += delta.get("partial_json", "")
                        elif kind == "message_start":
                            usage = (chunk.get("message") or {}).get("usage") or {}
                            tokens_in = usage.get("input_tokens", 0)
                        elif kind == "message_delta":
                            usage = chunk.get("usage") or {}
                            tokens_out = usage.get("output_tokens", tokens_out)
                    record(
                        UsageEvent(
                            self.label,
                            self.model,
                            response.status_code,
                            timer.ms(),
                            tokens_in,
                            tokens_out,
                            rate_limits(self.label, response.headers),
                        )
                    )
                    for index in sorted(blocks):
                        entry = blocks[index]
                        if entry["name"]:
                            yield ToolUse(
                                entry["id"] or f"call_{index}", entry["name"], entry["arguments"]
                            )
        except httpx.HTTPStatusError as exc:
            raise _status_error(exc, self.label, self.model, timer) from exc
        except (httpx.RequestError, httpx.InvalidURL) as exc:
            record(UsageEvent(self.label, self.model, 599, timer.ms()))
            raise ProviderError(UNREACHABLE) from exc


@dataclass(frozen=True)
class GeminiChatModel:
    model: str
    api_key: str = field(repr=False)
    label: str = "gemini"
    timeout: float = READ_TIMEOUT

    def stream(self, messages: list[dict], tools: list[dict]) -> Iterator[ModelEvent]:
        timer = Timer()
        system = "\n".join(m["content"] for m in messages if m["role"] == "system")
        contents: list[dict] = []
        for message in messages:
            role = message["role"]
            if role == "system":
                continue
            if role == "user":
                contents.append({"role": "user", "parts": [{"text": message["content"]}]})
            elif role == "assistant":
                parts: list[dict] = []
                if message.get("content"):
                    parts.append({"text": message["content"]})
                for call in message.get("tool_calls") or []:
                    function = call["function"]
                    parts.append(
                        {
                            "functionCall": {
                                "name": function["name"],
                                "args": _parse_args(function["arguments"]),
                            }
                        }
                    )
                contents.append({"role": "model", "parts": parts})
            elif role == "tool":
                contents.append(
                    {
                        "role": "user",
                        "parts": [
                            {
                                "functionResponse": {
                                    "name": message.get("name", ""),
                                    "response": {"result": message["content"]},
                                }
                            }
                        ],
                    }
                )
        body: dict[str, Any] = {"contents": contents}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if tools:
            body["tools"] = [{"functionDeclarations": [tool["function"] for tool in tools]}]
        usage_chunk: dict | None = None
        counter = 0
        try:
            with httpx.Client(
                timeout=_timeout(self.timeout), follow_redirects=False, trust_env=False
            ) as client:
                with client.stream(
                    "POST",
                    "https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{self.model}:streamGenerateContent?alt=sse",
                    headers={"x-goog-api-key": self.api_key},
                    json=body,
                ) as response:
                    response.raise_for_status()
                    for chunk in _sse(response):
                        if isinstance(chunk.get("usageMetadata"), dict):
                            usage_chunk = chunk
                        candidates = chunk.get("candidates") or []
                        if not candidates:
                            continue
                        parts = (candidates[0].get("content") or {}).get("parts") or []
                        for part in parts:
                            if part.get("thought"):
                                continue
                            if isinstance(part.get("text"), str) and part["text"]:
                                yield TextDelta(part["text"])
                            function_call = part.get("functionCall")
                            if isinstance(function_call, dict) and function_call.get("name"):
                                counter += 1
                                yield ToolUse(
                                    f"call_{counter}",
                                    function_call["name"],
                                    json.dumps(function_call.get("args") or {}),
                                )
                    tokens_in, tokens_out = token_counts(self.label, usage_chunk)
                    record(
                        UsageEvent(
                            self.label,
                            self.model,
                            response.status_code,
                            timer.ms(),
                            tokens_in,
                            tokens_out,
                            rate_limits(self.label, response.headers),
                        )
                    )
        except httpx.HTTPStatusError as exc:
            raise _status_error(exc, self.label, self.model, timer) from exc
        except (httpx.RequestError, httpx.InvalidURL) as exc:
            record(UsageEvent(self.label, self.model, 599, timer.ms()))
            raise ProviderError(UNREACHABLE) from exc


def configured_chat_model() -> ChatModel | None:
    """Padrão do servidor: None no modo mock, adaptador streaming no openai_compatible."""
    endpoint = server_endpoint()
    if endpoint is None:
        return None
    base_url, model, api_key = endpoint
    return OpenAIChatModel(base_url, model, api_key)
