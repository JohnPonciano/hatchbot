"""A data que os bots recebem: dia da semana certo, no fuso do Brasil."""

import json
from datetime import UTC, datetime

from app import clock
from app.providers import DraftContext, prompt_json


def test_weekday_follows_brazil_and_not_utc():
    # 01:30 de terça em UTC ainda é segunda à noite em São Paulo.
    late = datetime(2026, 12, 29, 1, 30, tzinfo=UTC)
    assert clock.today(late) == "segunda-feira, 28/12/2026"
    assert clock.now_text(late) == "segunda-feira, 28/12/2026, 22:30 (fuso America/Sao_Paulo)"


def test_every_prompt_carries_the_date():
    sent = json.loads(prompt_json(DraftContext.model_construct()))
    assert sent["agora"].startswith(clock.today())
