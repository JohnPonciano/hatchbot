"""Documentos do agente (AGENTS.md/MEMORY.md) e orçamento de contexto configurável."""

import json

from app import chat_history, memory


def test_parse_context_limits_defaults_and_clamps():
    assert memory.parse_context_limits("") == (80, 48_000)
    assert memory.parse_context_limits("não é json") == (80, 48_000)
    assert memory.parse_context_limits(json.dumps({"history_limit": 5, "history_chars": 10})) == (
        20, 8_000,
    )
    assert memory.parse_context_limits(json.dumps({
        "history_limit": 999, "history_chars": 999_999,
    })) == (400, 400_000)
    assert memory.parse_context_limits(json.dumps({"history_limit": "abc"})) == (80, 48_000)


def test_history_size_uses_custom_limits():
    size = chat_history.measure([100] * 50, limit=20, char_limit=1_000)
    assert size.used == 10
    assert size.chars_used == 1_000
    assert size.public(7)["limit"] == 20
    assert size.public(7)["chars_limit"] == 1_000


def test_compact_transcript_and_durable_facts():
    rows = [
        {"role": "user", "content": "oi", "bot_name": None},
        {"role": "assistant", "content": "olá", "bot_name": "ZaiZai"},
    ]
    transcript = chat_history.compact_transcript(rows)
    assert "[Pessoa] oi" in transcript
    assert "[ZaiZai] olá" in transcript
    huge = chat_history.compact_transcript(
        [{"role": "user", "content": "x" * 200_000, "bot_name": None}],
    )
    assert len(huge) <= chat_history.COMPACT_INPUT_LIMIT + 60
    summary = (
        "## Objetivo atual\n- seguir\n## Fatos duradouros\n"
        "- A loja abre às 9h\n- Prefere Pix\n## Pendências\n- nada registrado\n"
    )
    assert chat_history.durable_facts(summary) == ["A loja abre às 9h", "Prefere Pix"]
    assert memory.parse_context_limits("") == (80, 48_000)


def test_messages_respect_custom_budget():
    rows = [
        {"role": "user", "content": "x" * 2_000, "bot_name": None},
        {"role": "assistant", "content": "y" * 2_000, "bot_name": "ZaiZai"},
        {"role": "user", "content": "z" * 2_000, "bot_name": None},
    ]
    history = chat_history.messages(rows, limit=80, char_limit=3_000)
    assert len(history) == 2
    assert sum(len(item.content) for item in history) <= 3_000
