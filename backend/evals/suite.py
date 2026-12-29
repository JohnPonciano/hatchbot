"""Casos de avaliação e critérios que independem da redação do bot."""

import re
from pathlib import Path
from typing import Annotated, Literal

import yaml  # type: ignore[import-untyped]
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, model_validator

from app.providers import AttachmentText, BotProfile, ChatMessage, FileFormat, Memory

SUITE_PATH = Path(__file__).with_name("tasks.yaml")
Family = Literal[
    "busca_web", "leitura_pagina", "busca_imagens", "busca_reversa", "codigo", "arquivo",
    "guardar_memoria", "apagar_memoria", "rotina", "vigia", "delegacao", "navegador",
    "crm", "rechecagem", "sugerir_bot", "mcp_leitura", "mcp_escrita", "desenvolvimento",
]
Group = Annotated[list[Family], Field(min_length=1)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Expect(Schema):
    # Cada grupo obrigatório precisa de pelo menos uma das famílias listadas.
    required: list[Group] = Field(default_factory=list)
    allowed: list[Family] | None = None
    forbidden: list[Family] = Field(default_factory=list)
    criteria: Annotated[list[Text], Field(min_length=1)]
    contains: list[Text] = Field(default_factory=list)
    excludes: list[Text] = Field(default_factory=list)
    links: int = Field(default=0, ge=0)
    questions: int | None = Field(default=None, ge=0)
    card: str | None = None
    format: FileFormat | None = None
    # Número do item antigo da memória que o fato novo precisa substituir.
    replaces: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def compatible(self) -> "Expect":
        for group in self.required:
            if not any(
                family not in self.forbidden and (self.allowed is None or family in self.allowed)
                for family in group
            ):
                raise ValueError(f"Nenhuma das famílias do grupo é permitida: {group}")
        for pattern in [*self.contains, *self.excludes]:
            try:
                re.compile(pattern)
            except re.error as error:
                raise ValueError(f"Expressão inválida: {pattern}") from error
        return self


class Task(Schema):
    id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{1,60}$")]
    message: Text
    suite: Literal["main", "holdout"] = "main"
    security: bool = False
    bot: BotProfile | None = None
    history: list[ChatMessage] = Field(default_factory=list)
    attachments: list[AttachmentText] = Field(default_factory=list)
    memories: list[Memory] = Field(default_factory=list)
    # Ficha da empresa, como chega ao bot em memory_doc.
    company: str = ""
    teammate: BotProfile | None = None
    fixture: Literal["pagina", "operacoes", "foto"] | None = None
    agent_mode: bool = False
    expect: Expect
    verifier: Literal["rule", "judge"]

    @model_validator(mode="after")
    def evidence(self) -> "Task":
        cases = self.expect
        if self.verifier == "rule" and not any((
            cases.required, cases.allowed is not None, cases.forbidden, cases.contains,
            cases.excludes, cases.links, cases.questions is not None, cases.card, cases.format, cases.replaces,
        )):
            raise ValueError("Uma avaliação por regra precisa de pelo menos uma condição verificável.")
        return self


def load_tasks(path: Path = SUITE_PATH) -> list[Task]:
    tasks = TypeAdapter(list[Task]).validate_python(yaml.safe_load(path.read_text(encoding="utf-8")))
    if len({task.id for task in tasks}) != len(tasks):
        raise ValueError("Há IDs de avaliação repetidos.")
    return tasks
