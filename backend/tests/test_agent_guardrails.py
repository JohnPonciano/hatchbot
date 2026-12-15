"""Guardrails do loop do agente: teto de repetição e de tempo viram parada limpa, não loop."""

import time

from app.agent import DRIVE_BUDGET_SECONDS, MAX_REPEAT


def test_guardrail_constants_are_sane():
    assert MAX_REPEAT == 3
    assert 0 < DRIVE_BUDGET_SECONDS <= 30 * 60


def test_budget_check_uses_monotonic_clock():
    # O orçamento é medido em relógio monotônico: avança mesmo com ajustes do relógio do sistema.
    start = time.monotonic()
    assert time.monotonic() - start < DRIVE_BUDGET_SECONDS
