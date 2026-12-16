"""Protocolo AG-UI (motor fase 4): agentes externos plugam como bots do ZaiZai.

RunAgentInput entra; eventos SSE saem (RUN_STARTED, TEXT_MESSAGE_*, TOOL_CALL_*,
RUN_FINISHED/RUN_ERROR). O turno roda pelo mesmo run_turn do chat — ferramentas,
aprovações, memória revisada e créditos valem igual; só muda quem está ouvindo.
"""

import json
import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AguiMessage(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)

    id: str | None = None
    role: str = ""
    content: Any = None

    def text(self) -> str:
        """Texto da mensagem: string pura ou partes [{type: text, text}]."""
        if isinstance(self.content, str):
            return self.content
        if isinstance(self.content, list):
            parts = []
            for item in self.content:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict) and item.get("type") == "text" \
                        and isinstance(item.get("text"), str):
                    parts.append(item["text"])
            return "".join(parts)
        return ""


class RunAgentInput(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)

    thread_id: str = Field(default="", alias="threadId")
    run_id: str | None = Field(default=None, alias="runId")
    messages: list[AguiMessage] = Field(default_factory=list)


def new_run_id() -> str:
    return uuid.uuid4().hex


def run_started(thread_id: str, run_id: str) -> dict:
    return {"type": "RUN_STARTED", "threadId": thread_id, "runId": run_id}


def run_finished(thread_id: str, run_id: str, result: str | None) -> dict:
    event: dict[str, Any] = {"type": "RUN_FINISHED", "threadId": thread_id, "runId": run_id}
    if result:
        event["result"] = result
    return event


def run_error(message: str) -> dict:
    return {"type": "RUN_ERROR", "message": message[:500]}


def text_start(message_id: str) -> dict:
    return {"type": "TEXT_MESSAGE_START", "messageId": message_id, "role": "assistant"}


def text_content(message_id: str, delta: str) -> dict:
    return {"type": "TEXT_MESSAGE_CONTENT", "messageId": message_id, "delta": delta}


def text_end(message_id: str) -> dict:
    return {"type": "TEXT_MESSAGE_END", "messageId": message_id}


def tool_start(tool_call_id: str, name: str, parent_message_id: str) -> dict:
    return {"type": "TOOL_CALL_START", "toolCallId": tool_call_id,
            "toolCallName": name, "parentMessageId": parent_message_id}


def tool_end(tool_call_id: str) -> dict:
    return {"type": "TOOL_CALL_END", "toolCallId": tool_call_id}


def sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
