"""Janela do chat e recuperação de trechos relevantes de outros agentes da pessoa."""

import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from .db import Connection
from .memory import terms
from .providers import AgentChatExcerpt, ChatMessage, normalize

HISTORY_LIMIT = 80
HISTORY_CHARS = 2_400
HISTORY_CHAR_LIMIT = 48_000
RELATED_PER_AGENT = 2
RELATED_LIMIT = 8
RELATED_CHARS = 1_000
GENERIC_TERMS = {"obrigado", "obrigada", "tudo", "certo", "mensagem", "conversa", "agente", "quem"}


@dataclass(frozen=True)
class HistorySize:
    used: int
    chars_used: int

    def public(self, cleared_through: int) -> dict[str, int]:
        return {
            "used": self.used,
            "limit": HISTORY_LIMIT,
            "chars_used": self.chars_used,
            "chars_limit": HISTORY_CHAR_LIMIT,
            "cleared_through": cleared_through,
        }


def measure(lengths: list[int]) -> HistorySize:
    used = chars = 0
    for length in lengths[:HISTORY_LIMIT]:
        if chars == HISTORY_CHAR_LIMIT:
            break
        chars += min(length, HISTORY_CHARS, HISTORY_CHAR_LIMIT - chars)
        used += 1
    return HistorySize(used, chars)


def clip(content: str, limit: int) -> str:
    return content if len(content) <= limit else content[:limit - 1].rstrip() + "…"


def messages(rows: list[dict]) -> list[ChatMessage]:
    remaining = HISTORY_CHAR_LIMIT
    history = []
    for row in rows[:HISTORY_LIMIT]:
        if remaining <= 0:
            break
        limit = min(HISTORY_CHARS, remaining)
        text = clip(row["content"], limit)
        remaining -= min(len(row["content"]), limit)
        history.append(ChatMessage(role=row["role"], content=text, bot_name=row["bot_name"]))
    return list(reversed(history))


def chat_sizes(conn: Connection, conversation_id: UUID, cutoff: int) -> HistorySize:
    lengths = conn.execute(
        """SELECT length(content) AS size FROM messages
           WHERE conversation_id = %s AND id > %s ORDER BY id DESC LIMIT %s""",
        (conversation_id, cutoff, HISTORY_LIMIT),
    ).fetchall()
    return measure([row["size"] for row in lengths])


def related_chats(
    conn: Connection, company_id: UUID, user_id: UUID, conversation_id: UUID,
    query: str, since: datetime | None = None,
) -> list[AgentChatExcerpt]:
    """Busca em um conjunto limitado dos históricos que a própria pessoa pode abrir."""
    keywords = terms(query) - GENERIC_TERMS
    if not keywords:
        return []
    rows = conn.execute(
        """SELECT b.name, recent.id, recent.role, recent.content
           FROM conversations c JOIN bots b ON b.id = c.bot_id
           CROSS JOIN LATERAL (
               SELECT m.id, m.role, LEFT(m.content, 2400) AS content FROM messages m
               WHERE m.conversation_id = c.id AND m.id > c.cleared_through_message_id
                   AND m.kind = 'text' AND m.content <> ''
                   AND m.created_at >= COALESCE(%s::timestamptz, '-infinity')
               ORDER BY m.id DESC LIMIT %s
           ) recent
           WHERE c.company_id = %s AND c.user_id = %s AND c.id <> %s
           ORDER BY recent.id DESC LIMIT 400""",
        (since, HISTORY_LIMIT, company_id, user_id, conversation_id),
    ).fetchall()
    folded_query = normalize(query)
    named = {
        row["name"] for row in rows
        if re.search(rf"(?<!\w){re.escape(normalize(row['name']))}(?!\w)", folded_query)
    }
    ranked = []
    for row in rows:
        matches = len(keywords & terms(row["content"]))
        explicit = row["name"] in named
        if matches or explicit:
            ranked.append((explicit, matches, row["id"], row))

    per_bot: Counter[str] = Counter()
    excerpts = []
    for _, _, _, row in sorted(ranked, key=lambda hit: hit[:3], reverse=True):
        if per_bot[row["name"]] >= RELATED_PER_AGENT:
            continue
        per_bot[row["name"]] += 1
        excerpts.append(AgentChatExcerpt(
            agent=row["name"], role=row["role"], text=clip(row["content"], RELATED_CHARS),
        ))
        if len(excerpts) == RELATED_LIMIT:
            break
    return excerpts
