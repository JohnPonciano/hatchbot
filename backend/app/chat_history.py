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
    limit: int = HISTORY_LIMIT
    chars_limit: int = HISTORY_CHAR_LIMIT

    def public(self, cleared_through: int) -> dict[str, int]:
        return {
            "used": self.used,
            "limit": self.limit,
            "chars_used": self.chars_used,
            "chars_limit": self.chars_limit,
            "cleared_through": cleared_through,
        }


def measure(
    lengths: list[int], limit: int = HISTORY_LIMIT, char_limit: int = HISTORY_CHAR_LIMIT,
) -> HistorySize:
    used = chars = 0
    for length in lengths[:limit]:
        if chars == char_limit:
            break
        chars += min(length, HISTORY_CHARS, char_limit - chars)
        used += 1
    return HistorySize(used, chars, limit, char_limit)


def clip(content: str, limit: int) -> str:
    return content if len(content) <= limit else content[:limit - 1].rstrip() + "…"


def messages(
    rows: list[dict], limit: int = HISTORY_LIMIT, char_limit: int = HISTORY_CHAR_LIMIT,
) -> list[ChatMessage]:
    remaining = char_limit
    history = []
    for row in rows[:limit]:
        if remaining <= 0:
            break
        limit = min(HISTORY_CHARS, remaining)
        text = clip(row["content"], limit)
        remaining -= min(len(row["content"]), limit)
        history.append(ChatMessage(role=row["role"], content=text, bot_name=row["bot_name"]))
    return list(reversed(history))


def chat_sizes(
    conn: Connection, conversation_id: UUID, cutoff: int,
    limit: int = HISTORY_LIMIT, char_limit: int = HISTORY_CHAR_LIMIT,
) -> HistorySize:
    lengths = conn.execute(
        """SELECT length(content) AS size FROM messages
           WHERE conversation_id = %s AND id > %s ORDER BY id DESC LIMIT %s""",
        (conversation_id, cutoff, limit),
    ).fetchall()
    return measure([row["size"] for row in lengths], limit, char_limit)


def related_chats(
    conn: Connection, company_id: UUID, user_id: UUID, conversation_id: UUID,
    query: str, since: datetime | None = None,
) -> list[AgentChatExcerpt]:
    """Busca em um conjunto limitado dos históricos que a própria pessoa pode abrir."""
    keywords = terms(query) - GENERIC_TERMS
    if not keywords:
        return []
    rows = conn.execute(
        """SELECT b.id AS bot_id, b.name, recent.id, recent.role, recent.content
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
    # Procure também fora da janela recente. Limpe a consulta antes de montar a expressão OR.
    query_terms = " | ".join(sorted(keywords)[:24])
    archived = conn.execute(
        """WITH query AS (SELECT to_tsquery('portuguese', %s) AS words), matched AS (
               SELECT b.id AS bot_id, b.name, m.id, m.role, LEFT(m.content, 12000) AS full_content,
                      ts_rank(to_tsvector('portuguese', related_chat_terms(LEFT(m.content, 12000))), query.words) AS rank
               FROM messages m JOIN conversations c ON c.id = m.conversation_id
                   JOIN bots b ON b.id = c.bot_id CROSS JOIN query
               WHERE c.company_id = %s AND c.user_id = %s AND c.id <> %s
                   AND m.id > c.cleared_through_message_id AND m.id <> ALL(%s::bigint[])
                   AND m.kind = 'text' AND m.content <> ''
                   AND m.created_at >= COALESCE(%s::timestamptz, '-infinity')
                   AND to_tsvector('portuguese', related_chat_terms(LEFT(m.content, 12000))) @@ query.words
               ORDER BY rank DESC, m.id DESC LIMIT 40
           )
           SELECT bot_id, name, id, role,
                  CASE WHEN length(full_content) <= 1000 THEN full_content ELSE (
                      SELECT excerpt.text
                      FROM generate_series(1, length(full_content), 600) AS starts(position)
                      CROSS JOIN LATERAL (SELECT substring(full_content FROM position FOR 950) AS text) excerpt
                      ORDER BY ts_rank(to_tsvector('portuguese', related_chat_terms(excerpt.text)), query.words) DESC,
                               length(excerpt.text) DESC, position
                      LIMIT 1
                  ) END AS content
           FROM matched CROSS JOIN query ORDER BY rank DESC, id DESC""",
        (query_terms, company_id, user_id, conversation_id, [row["id"] for row in rows], since),
    ).fetchall()
    indexed_ids = {row["id"] for row in archived}
    rows.extend(archived)
    folded_query = normalize(query)
    named = {
        row["name"] for row in rows
        if re.search(rf"(?<!\w){re.escape(normalize(row['name']))}(?!\w)", folded_query)
    }
    ranked = []
    for row in rows:
        matches = len(keywords & terms(row["content"]))
        explicit = row["name"] in named
        if matches or explicit or row["id"] in indexed_ids:
            ranked.append((explicit, matches, row["id"], row))

    per_bot: Counter[str] = Counter()
    excerpts = []
    for _, _, _, row in sorted(ranked, key=lambda hit: hit[:3], reverse=True):
        if per_bot[row["name"]] >= RELATED_PER_AGENT:
            continue
        per_bot[row["name"]] += 1
        excerpts.append(AgentChatExcerpt(
            agent=row["name"], role=row["role"], text=clip(row["content"], RELATED_CHARS),
            bot_id=str(row["bot_id"]), message_id=row["id"],
        ))
        if len(excerpts) == RELATED_LIMIT:
            break
    return excerpts
