import json

import httpx
import pytest

from app.native_providers import native_provider
from app.providers import ChatContext, ProviderError
from app.usage import UsageEvent, rate_limits, record, recording, token_counts
from tests.test_flow import client, login, pytestmark  # noqa: F401
from tests.test_flow import accept_member, invite_member

CONTEXT = ChatContext(history=[], recent_checks=[], message="Tem lead fora do CRM?")
CHECK = '{"action":"check_missing_leads"}'


def use_transport(monkeypatch, handler):
    real = httpx.Client
    fake = lambda **options: real(transport=httpx.MockTransport(handler), **options)  # noqa: E731
    monkeypatch.setattr("app.native_providers.httpx.Client", fake)
    monkeypatch.setattr("app.providers.httpx.Client", fake)


def test_token_counts_per_provider():
    assert token_counts(
        "gemini",
        {
            "usageMetadata": {
                "promptTokenCount": 120,
                "candidatesTokenCount": 30,
                "thoughtsTokenCount": 10,
            }
        },
    ) == (120, 40)
    assert token_counts("anthropic", {"usage": {"input_tokens": 9, "output_tokens": 4}}) == (9, 4)
    assert token_counts("openai", {"usage": {"prompt_tokens": 7, "completion_tokens": 2}}) == (7, 2)
    assert token_counts("openai", {"usage": {"prompt_tokens": -3, "completion_tokens": "x"}}) == (
        0,
        0,
    )
    assert token_counts("gemini", None) == (0, 0)


def test_rate_limit_headers_are_normalized():
    headers = httpx.Headers(
        {
            "anthropic-ratelimit-requests-limit": "50",
            "anthropic-ratelimit-requests-remaining": "49",
            "anthropic-ratelimit-tokens-reset": "2026-12-08T21:00:00Z",
            "x-unrelated": "1",
        }
    )
    assert rate_limits("anthropic", headers) == {
        "requests_limit": 50,
        "requests_remaining": 49,
        "reset": "2026-12-08T21:00:00Z",
    }
    assert rate_limits("gemini", headers) == {}


def test_record_outside_recording_is_ignored():
    record(UsageEvent("mock", "simulado", 200, 1))
    with recording() as events:
        record(UsageEvent("mock", "simulado", 200, 1))
    assert len(events) == 1


@pytest.mark.parametrize(
    ("vendor", "body", "headers", "expected"),
    [
        (
            "openai",
            {
                "choices": [{"message": {"content": CHECK}}],
                "usage": {"prompt_tokens": 800, "completion_tokens": 20},
            },
            {"x-ratelimit-remaining-requests": "499", "x-ratelimit-limit-requests": "500"},
            (800, 20, {"requests_limit": 500, "requests_remaining": 499}),
        ),
        (
            "gemini",
            {
                "candidates": [{"content": {"parts": [{"text": CHECK}]}}],
                "usageMetadata": {"promptTokenCount": 600, "candidatesTokenCount": 15},
            },
            {},
            (600, 15, {}),
        ),
        (
            "anthropic",
            {
                "content": [{"type": "text", "text": CHECK}],
                "usage": {"input_tokens": 700, "output_tokens": 12},
            },
            {"anthropic-ratelimit-tokens-remaining": "39000"},
            (700, 12, {"tokens_remaining": 39000}),
        ),
    ],
)
def test_generation_calls_are_measured(monkeypatch, vendor, body, headers, expected):
    use_transport(monkeypatch, lambda request: httpx.Response(200, json=body, headers=headers))
    with recording() as events:
        native_provider(vendor, "demo-model", "synthetic-token").decide(CONTEXT)
    [event] = events
    assert (event.provider, event.model, event.status) == (vendor, "demo-model", 200)
    assert (event.tokens_in, event.tokens_out, event.limits) == expected
    assert "synthetic-token" not in json.dumps(event.limits)


@pytest.mark.parametrize("vendor", ["openai", "gemini"])
def test_rate_limited_call_is_recorded(monkeypatch, vendor):
    from app import providers as providers_module
    from app.retry import DEFAULT_POLICY

    use_transport(
        monkeypatch,
        lambda request: httpx.Response(
            429, json={"error": "slow down"}, headers={"x-ratelimit-remaining-requests": "0"}
        ),
    )
    monkeypatch.setattr(providers_module.time, "sleep", lambda _s: None)
    with recording() as events, pytest.raises(ProviderError, match="429"):
        native_provider(vendor, "demo-model", "synthetic-token").decide(CONTEXT)
    # 429 é transitório: o motor tenta até o teto, registrando cada tentativa.
    assert len(events) == DEFAULT_POLICY.max_attempts
    assert all(event.status == 429 for event in events)
    if vendor == "openai":
        assert events[-1].limits == {"requests_remaining": 0}


def test_usage_endpoint_counts_chat_turns(database):
    with client() as browser:
        assert browser.get("/api/usage").status_code == 401
        login(browser)
        before = browser.get("/api/usage").json()
        assert before["scope"] == "company"
        assert before["credits"]["monthly"] == 6000
        assert before["browser"]["available"] is False
        assert len(before["daily"]) == 7
        for _ in range(2):
            assert (
                browser.post("/api/chat", json={"content": "Tem lead fora do CRM?"}).status_code
                == 204
            )
        after = browser.get("/api/usage").json()
        assert after["today"]["calls"] == before["today"]["calls"] + 2
        # Duas respostas da ZaiZai no nível Equilibrado, 3,34 créditos cada.
        assert after["credits"]["used"] == pytest.approx(before["credits"]["used"] + 6.68)
        assert after["daily"][-1]["calls"] == after["today"]["calls"]
        [mock] = [m for m in after["models"] if m["provider"] == "mock"]
        assert mock["model"] == "simulado" and mock["calls"] >= 2 and mock["errors"] == 0


def test_failed_turn_is_recorded_as_error(database, monkeypatch):
    from app import providers as providers_module
    from app.retry import DEFAULT_POLICY

    monkeypatch.setenv("LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example.test/v1")
    monkeypatch.setenv("LLM_MODEL", "demo-model")
    monkeypatch.setattr(providers_module.time, "sleep", lambda _s: None)
    use_transport(monkeypatch, lambda request: httpx.Response(429, json={}))
    with client() as browser:
        login(browser)
        assert browser.post("/api/chat", json={"content": "oi"}).status_code == 502
        usage = browser.get("/api/usage").json()
        # Cada tentativa do retry é uma chamada registrada no uso.
        assert usage["week"]["rate_limited"] == DEFAULT_POLICY.max_attempts
        assert usage["week"]["errors"] == DEFAULT_POLICY.max_attempts
        assert usage["credits"]["used"] == 0


def test_member_sees_only_own_usage_but_company_credits(database):
    with client() as admin, client() as member:
        login(admin)
        token = invite_member(admin)
        accept_member(member, token)
        assert admin.post("/api/chat", json={"content": "Me ajuda com uma dúvida"}).status_code == 204
        mine = member.get("/api/usage").json()
        assert mine["scope"] == "user"
        assert mine["today"]["calls"] == 0
        assert mine["credits"]["used"] >= 1
