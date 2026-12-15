"""Provedor de chat via OpenCode: pronto para chave paga/Go, sem arrastar mídia/voz junto."""

import app.platform as platform_module
from app.providers import ChatCompletionsProvider, MockProvider, configured_provider


def _chat_provider_opencode(monkeypatch):
    monkeypatch.setattr(
        platform_module, "get_setting_cached",
        lambda key: "opencode" if key == "chat_provider" else None,
    )
    monkeypatch.setenv("OPENCODE_API_KEY", "oc-secret")
    monkeypatch.setenv("LLM_MODEL", "muse-ember-1.0")


def test_configured_provider_uses_opencode_inference_when_selected(monkeypatch):
    _chat_provider_opencode(monkeypatch)
    provider = configured_provider("equilibrado")
    assert isinstance(provider, ChatCompletionsProvider)
    assert provider.base_url.startswith("https://opencode.ai/inference/openai/v1")
    assert provider.model == "muse-ember-1.0"
    assert provider.extra_headers["User-Agent"] == "zaizai/1.0"
    assert len(provider.extra_headers["x-opencode-session"]) == 32


def test_opencode_chat_base_url_env_overrides_for_go(monkeypatch):
    _chat_provider_opencode(monkeypatch)
    monkeypatch.setenv("OPENCODE_CHAT_BASE_URL", "https://opencode.ai/inference/go/openai/v1")
    provider = configured_provider("equilibrado")
    assert isinstance(provider, ChatCompletionsProvider)
    assert provider.base_url == "https://opencode.ai/inference/go/openai/v1"


def test_opencode_chat_without_key_falls_through(monkeypatch):
    _chat_provider_opencode(monkeypatch)
    monkeypatch.delenv("OPENCODE_API_KEY")
    monkeypatch.delenv("WORKSTATION_MODEL_API_KEY", raising=False)
    assert isinstance(configured_provider("equilibrado"), MockProvider)


def test_media_client_stays_on_server_alibaba(monkeypatch):
    monkeypatch.setenv(
        "LLM_BASE_URL", "https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1",
    )
    monkeypatch.setenv("LLM_API_KEY", "server-key")
    chat = ChatCompletionsProvider("https://opencode.ai/inference/openai/v1", "muse-ember-1.0", "oc")
    media = chat._media_client()
    assert media is not chat
    assert media.base_url.startswith("https://token-plan.")
    assert media.api_key == "server-key"


def test_media_client_is_self_when_already_alibaba():
    chat = ChatCompletionsProvider(
        "https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1", "qwen", "k",
    )
    assert chat._media_client() is chat
