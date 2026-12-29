"""IA reserva e alerta de custo diário."""

import json
import re
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from app import cost_guard, fallback, providers, usage
from app.providers import ChatCompletionsProvider, ProviderError, configured_provider
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark  # noqa: F401

MAIN, SPARE = "principal.example.test", "reserva.example.test"


@pytest.fixture
def servers(monkeypatch):
    """Dois provedores de mentira. `answers` diz o que cada um devolve; `seen` guarda os pedidos."""
    for name, value in {
        "LLM_PROVIDER": "openai_compatible", "LLM_BASE_URL": f"https://{MAIN}/v1", "LLM_MODEL": "principal-1",
        "LLM_API_KEY": "chave-principal", "LLM_FALLBACK_BASE_URL": f"https://{SPARE}/v1",
        "LLM_FALLBACK_API_KEY": "chave-reserva", "LLM_FALLBACK_MODEL_EQUILIBRADO": "reserva-1",
    }.items():
        monkeypatch.setenv(name, value)
    answers: dict[str, object] = {MAIN: 503, SPARE: 200}
    seen: list[tuple[str, dict, str]] = []

    def handler(request):
        seen.append((request.url.host, json.loads(request.content), request.headers["authorization"]))
        answer = answers[request.url.host]
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, httpx.Response):
            return answer
        if answer != 200:
            return httpx.Response(answer, json={})
        return httpx.Response(200, json={
            "choices": [{"message": {"content": f"de {request.url.host}"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5}})

    real = httpx.Client
    monkeypatch.setattr(providers.httpx, "Client",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(providers.time, "sleep", lambda _: None)
    return answers, seen


def hosts(seen):
    return [host for host, _, _ in seen]


@pytest.mark.parametrize("failure", [500, 503, httpx.ConnectError("caiu"), httpx.ReadTimeout("demorou")])
def test_reserve_answers_when_the_main_provider_is_down(servers, failure):
    answers, seen = servers
    answers[MAIN] = failure
    assert configured_provider().complete("sistema", "oi") == f"de {SPARE}"
    assert hosts(seen) == [MAIN, SPARE]
    # Cada provedor recebe a própria chave e o próprio modelo.
    assert [(body["model"], key) for _, body, key in seen] == [
        ("principal-1", "Bearer chave-principal"), ("reserva-1", "Bearer chave-reserva")]


@pytest.mark.parametrize("status", [400, 401, 422, 429])
def test_client_errors_never_switch(servers, status):
    answers, seen = servers
    answers[MAIN] = status
    with pytest.raises(ProviderError, match=f"HTTP {status}"):
        configured_provider().complete("sistema", "oi")
    assert SPARE not in hosts(seen)


def test_both_down_reports_the_main_failure_and_tries_the_reserve_once(servers):
    answers, seen = servers
    answers[SPARE] = 401
    with pytest.raises(ProviderError, match="HTTP 503"):
        configured_provider().complete("sistema", "oi")
    assert hosts(seen) == [MAIN, SPARE, MAIN, MAIN]


@pytest.mark.parametrize("start, shown_text", [('{"action":"reply","text":"Bom dia', "Bom dia"), ('{"act', "")])
def test_stream_cut_in_the_middle(servers, start, shown_text):
    """Texto que já apareceu na tela não recomeça em outro modelo. Se nada apareceu, a reserva assume."""
    answers, seen = servers

    def broken():
        yield f"data: {json.dumps({'choices': [{'delta': {'content': start}}]})}\n\n".encode()
        raise httpx.ReadError("caiu no meio")

    answers[MAIN] = httpx.Response(200, headers={"content-type": "text/event-stream"}, content=broken())
    shown: list[str] = []
    if shown_text:
        with pytest.raises(ProviderError):
            configured_provider().complete("sistema", "oi", emit=shown.append)
    else:
        assert configured_provider().complete("sistema", "oi", emit=shown.append) == f"de {SPARE}"
    assert "".join(shown) == shown_text
    assert hosts(seen) == ([MAIN] if shown_text else [MAIN, SPARE])


def test_model_per_tier_and_options_only_the_main_provider_knows(servers, monkeypatch):
    _, seen = servers
    monkeypatch.setenv("LLM_BASE_URL", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1")
    monkeypatch.setenv("LLM_FALLBACK_MODEL_RAPIDO", "reserva-leve")
    servers[0]["dashscope-intl.aliyuncs.com"] = 503
    configured_provider("rapido").complete("sistema", "oi")
    configured_provider("avancado").complete("sistema", "oi")
    assert "enable_thinking" in seen[0][1] and "enable_thinking" not in seen[1][1]
    assert [body["model"] for host, body, _ in seen if host == SPARE] == ["reserva-leve", "reserva-1"]


def test_off_without_settings_and_never_for_own_key_or_local_ai(servers, monkeypatch):
    from app.local_providers import local_provider
    from app.native_providers import native_provider

    assert native_provider("openai", "gpt-x", "sk-da-pessoa").backup is None
    assert local_provider("ollama", "qwen").backup is None
    monkeypatch.setenv("LLM_FALLBACK_BASE_URL", "https://usuario:senha@reserva.example.test/v1")
    assert fallback.reserve("equilibrado") is None
    monkeypatch.setenv("LLM_FALLBACK_BASE_URL", "")
    assert configured_provider().backup is None
    with pytest.raises(ProviderError, match="HTTP 503"):
        configured_provider().complete("sistema", "oi")
    assert set(hosts(servers[1])) == {MAIN}


def test_switch_is_recorded_and_shown_in_the_platform(database, servers):  # noqa: F811
    ana = login(client())
    me = ana.get("/api/me").json()
    with usage.recording() as calls:
        configured_provider().complete("sistema", "oi")
        configured_provider().complete("sistema", "oi")
    with database() as conn, conn.transaction():
        usage.save(conn, UUID(me["company_id"]), UUID(me["id"]), None, calls)
        rows = conn.execute("SELECT type, payload FROM product_events").fetchall()
    assert rows == [{"type": "provider_fallback", "payload": {"calls": 2}}]
    reserve = ana.get("/api/platform/metrics").json()["reserve"]
    assert reserve == {"configured": True, "answered": 2, "failed": 0}


def test_daily_cost_alert(database, monkeypatch):  # noqa: F811
    ana, bruno = login(client()), login(client(), "bruno@demo.local")
    me, other = ana.get("/api/me").json(), bruno.get("/api/me").json()

    def spend(person, provider, model, tokens_out, days=0, status=200):
        with database() as conn, conn.transaction():
            conn.execute(
                """INSERT INTO llm_usage (company_id, user_id, provider, model, status, latency_ms, tokens_out, created_at)
                   VALUES (%s, %s, %s, %s, %s, 1, %s, now() - %s * interval '1 day')""",
                (person["company_id"], person["id"], provider, model, status, tokens_out, days))

    with database() as conn, conn.transaction():
        conn.execute("DELETE FROM llm_usage")
    ana.put("/api/platform/settings", json={"daily_cost_alert_usd": 5})
    # Preço de referência: US$ 6 por milhão de tokens de saída.
    spend(me, "openai_compatible", "qwen3.8-max", 500_000)
    assert ana.get("/api/platform/metrics").json()["cost"] == {"limit_usd": 5, "items": []}
    spend(me, "reserva", "qwen3.8-max", 500_000)
    # Ontem, com um modelo sem preço conhecido: vale o do nível Equilibrado (US$ 10).
    spend(other, "openai_compatible", "modelo-novo", 1_000_000, days=1)
    # Não entram: chave própria, chamada que falhou e gasto antigo.
    spend(other, "openai", "gpt-x", 9_000_000)
    spend(other, "openai_compatible", "qwen3.8-max", 9_000_000, status=500)
    spend(other, "openai_compatible", "qwen3.8-max", 9_000_000, days=9)
    items = ana.get("/api/platform/metrics").json()["cost"]["items"]
    assert [(item["company_id"], item["usd"]) for item in items] == [
        (me["company_id"], 6.0), (other["company_id"], 10.0)]
    # Só avisa: ninguém é bloqueado, e 0 desliga.
    assert bruno.get("/api/me").status_code == 200
    updated = ana.put("/api/platform/settings", json={"daily_cost_alert_usd": 0}).json()
    assert updated["limits"]["daily_cost_alert_usd"]["value"] == 0
    assert ana.get("/api/platform/metrics").json()["cost"]["items"] == []


def test_reserve_label_is_the_one_the_index_uses():
    assert usage.RESERVE == "reserva" and isinstance(
        ChatCompletionsProvider("https://a.example/v1", "m", "k").backup, type(None))


def test_compose_hands_the_settings_to_every_service_that_talks_to_the_model():
    """O compose lista as variáveis uma a uma: a que faltar lá nunca chega em produção."""
    text = (Path(__file__).parents[2] / "compose.yaml").read_text()
    services = [part for part in re.split(r"\n(?=  [a-z-]+:\n)", text) if "      LLM_BASE_URL:" in part]
    assert len(services) >= 3
    for name in ["BASE_URL", "API_KEY", *(f"MODEL_{tier.upper()}" for tier in fallback.TIERS)]:
        assert all(f"      LLM_FALLBACK_{name}:" in part for part in services), name
    assert "      DAILY_COST_ALERT_USD:" in text


def test_owner_hears_once_about_each_outage(database, servers, monkeypatch):  # noqa: F811
    ana = login(client())
    me = ana.get("/api/me").json()

    def turn(at):
        with usage.recording() as calls:
            try:
                configured_provider().complete("sistema", "oi")
            except ProviderError:
                pass
        with database() as conn, conn.transaction():
            usage.save(conn, UUID(me["company_id"]), UUID(me["id"]), None, calls)
        with database() as conn:
            cost_guard.warn_owner(conn, now=at)
        with database() as conn, conn.transaction():
            return [row["content"] for row in conn.execute(
                "SELECT content FROM messages WHERE payload->>'topic' = 'ai_reserve' ORDER BY id").fetchall()]

    monkeypatch.setattr(cost_guard, "last_look", 0.0)
    assert ["reserva assumiu" in text for text in turn(1000.0)] == [True]
    assert len(turn(2000.0)) == 1
    with database() as conn, conn.transaction():
        conn.execute("UPDATE llm_usage SET status = 503")
    monkeypatch.setenv("LLM_FALLBACK_BASE_URL", "")
    assert "também não respondeu" in turn(3000.0)[-1]
    with database() as conn, conn.transaction():
        conn.execute("DELETE FROM llm_usage")
    for step in range(3):
        said = turn(4000.0 + 100 * step)
    assert "não há reserva" in said[-1] and len(said) == 3
