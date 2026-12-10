"""Voz: mensagem de voz transcrita pelo realtime (falso, local) e marcada como voz no chat."""

import io
import wave

import pytest

from app import voice
from tests.test_agent import new_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database
from tests.voice_fake import FakeRealtime


def wav(seconds: float = 1.0, rate: int = 16_000, channels: int = 1) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(b"\x01\x00" * int(rate * seconds) * channels)
    return buffer.getvalue()


@pytest.fixture
def realtime(monkeypatch):
    fake = FakeRealtime().start()
    monkeypatch.setenv("VOICE_ENABLED", "1")
    monkeypatch.setenv("VOICE_REALTIME_URL", fake.url)
    monkeypatch.setenv("LLM_API_KEY", "sk-sp-teste")
    yield fake
    fake.stop()


def transcribe(browser, body: bytes, content_type: str = "audio/wav", **params):
    return browser.post("/api/voice/transcribe", content=body, headers={"Content-Type": content_type}, params=params)


def test_names_are_fixed_in_the_transcript():
    assert voice.fix_names("Oi Jajá, chama a lia e o Zai Zai") == "Oi ZaiZai, chama a lia e o ZaiZai"
    assert voice.fix_names("oi jajá, chama a lia", ["Lia"]) == "oi ZaiZai, chama a Lia"
    assert voice.fix_names("aliado", ["Lia"]) == "aliado"


def test_realtime_url_comes_from_the_alibaba_host(monkeypatch):
    monkeypatch.delenv("VOICE_REALTIME_URL", raising=False)
    monkeypatch.delenv("VOICE_MODEL", raising=False)
    monkeypatch.setenv("LLM_BASE_URL", "https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1")
    assert voice.realtime_url() == (
        "wss://token-plan.ap-southeast-1.maas.aliyuncs.com/api-ws/v1/realtime?model=qwen-audio-3.0-realtime-plus")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.openai.com/v1")
    assert voice.realtime_url() is None


@needs_database
def test_voice_message_is_transcribed_and_charged(database, realtime):  # noqa: F811
    with client() as browser:
        login(browser)
        bot_id = new_bot(browser)
        assert browser.get("/api/voice").json()["enabled"] is True
        response = transcribe(browser, wav(1.5), bot_id=bot_id)
        assert response.status_code == 200, response.text
        assert response.json() == {"text": "oi ZaiZai, chama a Lia", "seconds": 1.5}
        # A chave fica no servidor; o realtime recebeu só texto, sem turnos automáticos.
        assert realtime.headers["authorization"] == "Bearer sk-sp-teste"
        update = realtime.received[0]
        assert update["type"] == "session.update"
        assert update["session"]["modalities"] == ["text"] and update["session"]["turn_detection"] is None
        assert [event["type"] for event in realtime.received[-2:]] == ["input_audio_buffer.commit", "response.create"]
        assert realtime.audio_bytes == 48_000

        sent = browser.post("/api/chat", json={"content": response.json()["text"], "bot_id": bot_id, "source": "voice"})
        assert sent.status_code == 204, sent.text
        messages = browser.get("/api/chat", params={"bot_id": bot_id}).json()
        question = next(item for item in messages if item["role"] == "user")
        assert question["payload"]["source"] == "voice"

    with database() as conn:
        row = conn.execute("SELECT provider, tokens_in, tokens_out FROM llm_usage WHERE provider = 'alibaba_realtime'").fetchone()
        assert (row["tokens_in"], row["tokens_out"]) == (120, 2)
        charged = conn.execute("SELECT kind, credits FROM credit_ledger WHERE kind = 'voice'").fetchone()
        assert charged is not None and charged["credits"] > 0


@needs_database
def test_bad_audio_and_policies_are_refused(database, realtime, monkeypatch):  # noqa: F811
    with client() as browser:
        login(browser)
        assert transcribe(browser, wav(0.1)).status_code == 422
        assert transcribe(browser, wav(1, rate=44_100)).json()["detail"] == "Mande o áudio em PCM16 mono de 16 kHz."
        monkeypatch.setenv("VOICE_MAX_SECONDS", "5")
        assert transcribe(browser, wav(9)).status_code == 413
        assert transcribe(browser, b"\x00\x01" * 16_000, "application/octet-stream").status_code == 200
        assert browser.post("/api/voice/transcribe", content=wav(), headers={"X-Dot-Request": ""}).status_code == 403

        realtime.error = "quota exceeded"
        failed = transcribe(browser, wav())
        assert failed.status_code == 502 and "quota exceeded" in failed.json()["detail"]
        realtime.error = None

        with database() as conn:
            conn.execute("UPDATE companies SET allow_external_ai = false")
        blocked = transcribe(browser, wav())
        assert blocked.status_code == 403 and "administrador" in blocked.json()["detail"]
        assert browser.get("/api/voice").json()["enabled"] is False

    monkeypatch.setenv("VOICE_ENABLED", "0")
    with client() as browser:
        login(browser)
        assert transcribe(browser, wav()).status_code == 503
