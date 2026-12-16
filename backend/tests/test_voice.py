"""Voz: mensagem de voz transcrita pelo realtime (falso, local) e marcada como voz no chat."""

import asyncio
import io
import json
import wave
from contextlib import asynccontextmanager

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


def test_voice_message_limit_defaults_to_five_minutes(monkeypatch):
    from app import platform

    monkeypatch.setattr(platform, "get_setting_cached", lambda _key: None)
    monkeypatch.delenv("VOICE_MAX_SECONDS", raising=False)
    assert voice.max_seconds() == 300
    assert voice.public_config(True)["max_seconds"] == 300


def test_call_instructions_carry_long_term_context():
    notes = ("Resumo do trecho antigo desta conversa:\nLoja abre às 9h\n\n"
             "Fatos guardados:\n- Cliente é a Flora")
    text = voice.call_instructions(
        "Hanni", "Cuida da agenda.", [("Pessoa", "oi")], context_notes=notes)
    assert "o que você já sabe da pessoa" in text.lower()
    assert "Loja abre às 9h" in text and "Cliente é a Flora" in text
    bare = voice.call_instructions("Hanni", "Cuida da agenda.", [])
    assert "Fatos guardados" not in bare


def test_names_are_fixed_in_the_transcript():
    assert voice.fix_names("Oi Jajá, chama a lia e o Zai Zai") == "Oi ZaiZai, chama a lia e o ZaiZai"
    assert voice.fix_names("oi jajá, chama a lia", ["Lia"]) == "oi ZaiZai, chama a Lia"
    assert voice.fix_names("aliado", ["Lia"]) == "aliado"


def test_compatible_voice_call_executes_public_read_and_resumes(monkeypatch):
    instructions = []
    tool_calls = []

    class Socket:
        async def send(self, payload):
            instructions.append(json.loads(payload))

        async def __aiter__(self):
            for event in (
                {"type": "response.created", "response": {"id": "voice-1"}},
                {"type": "response.function_call_arguments.done", "response_id": "voice-1",
                 "call_id": "page-1", "name": "ler_pagina_publica",
                 "arguments": '{"url":"https://example.org/guia"}'},
                {"type": "response.done", "response": {"id": "voice-1"}},
            ):
                yield json.dumps(event)

    @asynccontextmanager
    async def session():
        yield Socket()

    class Browser:
        async def receive(self):
            await asyncio.Event().wait()

        async def send_json(self, value):
            pass

    def read(url):
        tool_calls.append(url)
        return voice.public_pages.Page(url, "Guia", "Uma consulta somente leitura.")

    monkeypatch.setenv("VOICE_MODEL", "qwen3.8-omni-flash-realtime")
    monkeypatch.setattr(voice, "session", session)
    monkeypatch.setattr(voice.public_pages, "read_public_page", read)
    asyncio.run(voice.call(Browser(), voice.call_instructions("ZaiZai", "", []), max_seconds=5))
    assert instructions[0]["session"]["tools"] == [voice.READ_PAGE_TOOL]
    assert tool_calls == ["https://example.org/guia"]
    returned = instructions[-2]["item"]
    assert returned["call_id"] == "page-1" and "somente leitura" in returned["output"]
    assert instructions[-1]["type"] == "response.create"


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


ORIGIN = {"origin": "http://testserver"}


def until(ws, kind: str) -> list:
    """Lê eventos da ligação até chegar um do tipo pedido; devolve todos (bytes inclusive)."""
    seen = []
    while True:
        message = ws.receive()
        if message.get("bytes") is not None:
            seen.append(message["bytes"])
            continue
        event = json.loads(message["text"])
        seen.append(event)
        if event["type"] == kind:
            return seen


@needs_database
def test_call_bridges_audio_and_saves_the_transcript(database, realtime):  # noqa: F811
    realtime.transcript = "oi jajá, como foi o dia da lia?"
    with client() as browser:
        login(browser)
        bot_id = new_bot(browser)
        with browser.websocket_connect(f"/api/voice/call?bot_id={bot_id}", headers=ORIGIN) as ws:
            ready = until(ws, "ready")[-1]
            assert ready["max_seconds"] == 15 * 60
            ws.send_bytes(b"\x01\x00" * 8_000)  # meio segundo de fala
            events = until(ws, "bot")
            audio = [item for item in events if isinstance(item, bytes)]
            assert audio and len(audio[0]) == 4_800
            states = [item["state"] for item in events if isinstance(item, dict) and item["type"] == "state"]
            assert {"thinking", "speaking"} <= set(states)
            assert events[-1]["text"] == "Oi! Aqui é a ZaiZai."
            heard = [item["text"] for item in events if isinstance(item, dict) and item["type"] == "user"]
            assert heard == ["oi ZaiZai, como foi o dia da Lia?"]
            ws.send_text(json.dumps({"type": "hangup"}))
            assert until(ws, "ended")[-1]["reason"] == "hangup"

        # A sessão realtime recebeu as instruções do bot e a detecção de turno do servidor.
        session = realtime.received[0]["session"]
        assert session["turn_detection"]["type"] == "server_vad" and "audio" in session["modalities"]
        assert "Lia" in session["instructions"] and "ligação" in session["instructions"]
        assert realtime.headers["authorization"] == "Bearer sk-sp-teste"

        messages = browser.get("/api/chat", params={"bot_id": bot_id}).json()
        said = [(item["role"], item["content"]) for item in messages if (item.get("payload") or {}).get("call")]
        # A fala da pessoa fica antes da resposta, mesmo com a transcrição chegando depois.
        assert said[:2] == [("user", "oi ZaiZai, como foi o dia da Lia?"), ("assistant", "Oi! Aqui é a ZaiZai.")]
        assert messages[-1]["kind"] == "status" and messages[-1]["content"].startswith("Ligação encerrada")

    with database() as conn:
        assert conn.execute("SELECT 1 FROM credit_ledger WHERE kind = 'voice'").fetchone() is not None
        row = conn.execute("SELECT tokens_in FROM llm_usage WHERE provider = 'alibaba_realtime'").fetchone()
        assert row["tokens_in"] == 300


@needs_database
def test_call_barge_in_drops_the_old_answer(database, realtime):  # noqa: F811
    realtime.barge_in = True
    with client() as browser:
        login(browser)
        with browser.websocket_connect("/api/voice/call", headers=ORIGIN) as ws:
            until(ws, "ready")
            ws.send_bytes(b"\x01\x00" * 8_000)
            first = until(ws, "bot.delta")
            assert not any(isinstance(item, bytes) for item in first)
            while ws.receive().get("bytes") is None:  # espera o primeiro pedaço da voz do bot
                pass
            ws.send_bytes(b"\x01\x00" * 1_600)  # a pessoa fala por cima
            events = until(ws, "bot")
            assert any(isinstance(item, dict) and item["type"] == "interrupt" for item in events)
            assert not any(isinstance(item, bytes) for item in events)  # o resto da resposta antiga caiu fora
            assert events[-1]["interrupted"] is True
            ws.send_text(json.dumps({"type": "hangup"}))
            until(ws, "ended")


@needs_database
def test_call_is_refused_without_session_origin_or_policy(database, realtime, monkeypatch):  # noqa: F811
    from app import voice as voice_module

    with client() as browser:
        login(browser)
        with browser.websocket_connect("/api/voice/call", headers={"origin": "http://evil.example"}) as ws:
            assert "Sessão inválida" in ws.receive_json()["message"]
        # Uma ligação por pessoa (depois de esperar a anterior fechar).
        monkeypatch.setattr(voice_module, "wait_for_slot", lambda *args, **kwargs: asyncio.sleep(0))
        with voice_module.call_slot(browser.get("/api/me").json()["id"]):
            with browser.websocket_connect("/api/voice/call", headers=ORIGIN) as ws:
                assert "já está numa ligação" in ws.receive_json()["message"]
        with database() as conn:
            conn.execute("UPDATE companies SET allow_external_ai = false")
        with browser.websocket_connect("/api/voice/call", headers=ORIGIN) as ws:
            assert "administrador" in ws.receive_json()["message"]


@needs_database
def test_call_ends_at_the_time_limit(database, realtime, monkeypatch):  # noqa: F811
    real_call = voice.call

    async def short(browser, instructions, names=(), **options):
        return await real_call(browser, instructions, names, max_seconds=0.5, **options)

    monkeypatch.setattr(voice, "call", short)
    with client() as browser:
        login(browser)
        with browser.websocket_connect("/api/voice/call", headers=ORIGIN) as ws:
            assert until(ws, "ended")[-1]["reason"] == "limit"
        status = browser.get("/api/chat").json()[-1]
        assert status["kind"] == "status" and "limite de tempo" in status["content"]


@needs_database
def test_voice_and_style_are_saved_previewed_and_used_in_the_call(database, realtime):  # noqa: F811
    realtime.voices = {"Ethan", "Cherry"}
    with client() as browser:
        login(browser)
        bot_id = new_bot(browser)
        config = browser.get("/api/voice").json()
        assert {"id": "", "label": "Padrão do modelo"} in config["voices"]
        assert [style["id"] for style in config["styles"]][0] == "natural"
        assert browser.get("/api/voice/prefs", params={"bot_id": bot_id}).json() == {"voice": "", "style": "natural"}

        sample = browser.post("/api/voice/preview", json={"voice": "Ethan", "style": "calma"})
        assert sample.status_code == 200, sample.text
        assert sample.headers["content-type"] == "audio/wav"
        with wave.open(io.BytesIO(sample.content)) as reader:
            assert reader.getframerate() == 24_000 and reader.getnframes() == 4_800
        assert realtime.voice == "Ethan" and "devagar" in realtime.received[0]["session"]["instructions"]
        assert browser.post("/api/voice/preview", json={"voice": "Nope"}).status_code == 422

        saved = browser.post("/api/voice/prefs", json={"bot_id": bot_id, "voice": "Ethan", "style": "profissional"})
        assert saved.status_code == 200
        assert browser.post("/api/voice/prefs", json={"voice": "Nope"}).status_code == 422
        # Cada conversa tem a sua: a ZaiZai continua na padrão.
        assert browser.get("/api/voice/prefs").json() == {"voice": "", "style": "natural"}

        realtime.received.clear()
        with browser.websocket_connect(f"/api/voice/call?bot_id={bot_id}", headers=ORIGIN) as ws:
            until(ws, "ready")
            ws.send_text(json.dumps({"type": "hangup"}))
            until(ws, "ended")
        session = realtime.received[0]["session"]
        assert session["voice"] == "Ethan" and "profissional" in session["instructions"]


@needs_database
def test_call_falls_back_to_the_default_voice_when_refused(database, realtime, monkeypatch):  # noqa: F811
    monkeypatch.setenv("VOICE_VOICES", "Ghost:Fantasma")
    realtime.voices = {"Cherry"}
    with client() as browser:
        login(browser)
        assert browser.post("/api/voice/prefs", json={"voice": "Ghost", "style": "natural"}).status_code == 200
        with browser.websocket_connect("/api/voice/call", headers=ORIGIN) as ws:
            events = until(ws, "notice")
            assert "voz padrão" in events[-1]["message"]
            until(ws, "ready")
            ws.send_bytes(b"\x01\x00" * 8_000)
            until(ws, "bot")  # a ligação segue normal na voz padrão
            ws.send_text(json.dumps({"type": "hangup"}))
            assert until(ws, "ended")[-1]["reason"] == "hangup"
    updates = [event["session"] for event in realtime.received if event["type"] == "session.update"]
    assert updates[0]["voice"] == "Ghost" and "voice" not in updates[-1]


def test_a_new_call_waits_for_the_previous_one_to_close():
    async def scenario():
        with voice.call_slot("ana"):
            asyncio.get_running_loop().call_later(0.3, voice._active_calls.discard, "ana")
            await voice.wait_for_slot("ana", 2)
            return "ana" not in voice._active_calls
    assert asyncio.run(scenario())
