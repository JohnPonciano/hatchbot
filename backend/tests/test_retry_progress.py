"""Motor fase 3: retry de falha transitória no provedor e lembrete de progresso."""

import httpx
import pytest

from app import providers, progress
from app.providers import ChatCompletionsProvider, ProviderError
from app.retry import delay_for, retry_after_seconds, should_retry


def test_retry_policy_only_for_transient_failures():
    assert should_retry(429, 1, emitted=False)
    assert should_retry(503, 2, emitted=False)
    assert should_retry(None, 1, emitted=False)  # rede/timeout
    assert not should_retry(400, 1, emitted=False)
    assert not should_retry(401, 1, emitted=False)
    assert not should_retry(429, 3, emitted=False)  # teto de tentativas
    assert not should_retry(429, 1, emitted=True)  # texto já foi à tela: não recomeça


def test_delay_grows_caps_and_honors_retry_after():
    assert delay_for(1) == pytest.approx(0.7)
    assert delay_for(2) == pytest.approx(1.4)
    assert delay_for(9) == pytest.approx(10.0)
    assert delay_for(1, retry_after=30) == pytest.approx(15.0)
    assert retry_after_seconds("3") == 3.0
    assert retry_after_seconds("lixo") is None
    assert retry_after_seconds("999") == 120.0


def test_progress_reminder_due_after_quiet_stage():
    assert not progress.due_for_reminder(100.0, 119.0)
    assert progress.due_for_reminder(100.0, 121.0)
    assert progress.reminder_text("Pesquisando na internet…", 47.9) == (
        "Pesquisando na internet… (há 47s)")


def _provider(monkeypatch, handler):
    real_client = httpx.Client
    monkeypatch.setattr(
        providers.httpx, "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    sleeps: list[float] = []
    monkeypatch.setattr(providers.time, "sleep", sleeps.append)
    return ChatCompletionsProvider(
        base_url="https://api.example.test/v1", model="modelo-teste", api_key="chave"), sleeps


def _ok(request):
    return httpx.Response(200, json={"choices": [{"message": {"content": "resposta certa"}}]})


def test_provider_retries_transient_statuses_then_succeeds(monkeypatch):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(429, headers={"retry-after": "0"}, json={"error": "slow down"})
        return _ok(request)

    provider, sleeps = _provider(monkeypatch, handler)
    assert provider.complete("sistema", "pergunta") == "resposta certa"
    assert calls["n"] == 3
    assert len(sleeps) == 2


def test_provider_does_not_retry_client_errors(monkeypatch):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(400, json={"error": "bad request"})

    provider, sleeps = _provider(monkeypatch, handler)
    with pytest.raises(ProviderError, match="HTTP 400"):
        provider.complete("sistema", "pergunta")
    assert calls["n"] == 1 and sleeps == []
