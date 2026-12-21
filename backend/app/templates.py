"""Portable, versioned bot profiles. Only the fields of TemplatePackage are shared."""

import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from .browser import APPS
from .db import Connection
from .providers import HANNI_NAME, BotColor, BotFocus, BotShape, BotTone, ModelTier

TOOL_IDS = {tool.id for tool in APPS}
TOOLS = [{"id": tool.id, "name": tool.name} for tool in APPS]
PAGE_SIZE = 24
NAME = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=48,
                                         pattern=r"\A[^\x00]*\Z")]
SENSITIVE_TEXT = re.compile(
    r"[^\s<>@]+@[^\s<>@]+\.[a-z]{2,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|\b(?:bearer\s+[\w.-]{12,}|sk-[\w-]{16,}|gh[pousr]_[\w]{16,}|AIza[\w-]{30,})"
    r"|\beyJ[\w-]+\.eyJ[\w-]+\.[\w-]+"
    r"|\b(?:api[_ -]?key|password|senha|token)\s*[:=]\s*[\"']?\S{8,}",
    re.IGNORECASE,
)


class BotInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: NAME
    # 4000: o briefing pode voltar já acrescido das skills embutidas na criação (bot_skills).
    instructions: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
    ]
    focus: BotFocus
    # Skills específicas do catálogo embutido; vazio = combinação automática no uso.
    skills: Annotated[list[str], Field(max_length=6)] = Field(default_factory=list)
    tone: BotTone = "friendly"
    color: BotColor = "pearl"
    shape: BotShape = "round"
    model_tier: ModelTier = "equilibrado"
    default_plugins: Annotated[list[str], Field(max_length=3)] = Field(default_factory=list)

    @field_validator("skills")
    @classmethod
    def known_skills(cls, value: list[str]) -> list[str]:
        from . import bot_skills

        known = {skill.id for skill in bot_skills.SKILLS}
        picked = [item for item in dict.fromkeys(value) if item in known]
        if len(picked) != len(value):
            raise ValueError("Escolha skills do catálogo do ZaiZai.")
        return picked

    @field_validator("default_plugins")
    @classmethod
    def known_plugins(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value) or any(plugin not in TOOL_IDS for plugin in value):
            raise ValueError("Escolha ferramentas diferentes do catálogo do ZaiZai.")
        return value


class TemplatePackage(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[1]
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=280)] = ""
    bot: BotInput

    @model_validator(mode="after")
    def review_text(self) -> "TemplatePackage":
        if self.bot.name.casefold() == HANNI_NAME.casefold():
            raise ValueError("Escolha outro nome para o template.")
        for text in (self.description, self.bot.name, self.bot.instructions):
            if "\x00" in text or SENSITIVE_TEXT.search(text):
                raise ValueError("Revise o texto do template e remova e-mails ou credenciais.")
        return self


class Publication(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    bot_id: Annotated[UUID, Field(strict=False)]
    template: TemplatePackage


class TemplateInstall(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: NAME


class TemplateImport(TemplateInstall):
    template: TemplatePackage


class Listing(BaseModel):
    id: UUID
    template: TemplatePackage
    published_at: datetime
    mine: bool


class Catalog(BaseModel):
    items: list[Listing]
    tools: list[dict[str, str]]
    has_more: bool


def list_templates(conn: Connection, viewer: UUID, query: str, mine: bool, page: int) -> Catalog:
    rows = conn.execute(
        """SELECT id, template, published_at, publisher_id = %s AS mine
           FROM bot_templates
           WHERE (NOT %s OR publisher_id = %s)
             AND strpos(lower((template->'bot'->>'name') || ' ' || (template->>'description')),
                        lower(%s)) > 0
           ORDER BY published_at DESC, id DESC LIMIT %s OFFSET %s""",
        (viewer, mine, viewer, query, PAGE_SIZE + 1, (page - 1) * PAGE_SIZE),
    ).fetchall()
    return Catalog(
        items=[Listing.model_validate(row) for row in rows[:PAGE_SIZE]],
        tools=TOOLS,
        has_more=len(rows) > PAGE_SIZE,
    )


def publish(conn: Connection, publisher: UUID, template: TemplatePackage) -> Listing:
    row = conn.execute(
        """INSERT INTO bot_templates (publisher_id, template) VALUES (%s, %s)
           RETURNING id, template, published_at, true AS mine""",
        (publisher, Jsonb(template.model_dump())),
    ).fetchone()
    return Listing.model_validate(row)
