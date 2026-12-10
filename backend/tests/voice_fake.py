"""Servidor realtime falso, no padrão OpenAI Realtime, para os testes de voz."""

import asyncio
import base64
import json
import threading
from dataclasses import dataclass, field
from typing import Any

from websockets.asyncio.server import serve


@dataclass
class FakeRealtime:
    transcript: str = "oi jajá, chama a lia"
    # Como na Alibaba: às vezes a transcrição chega depois do response.done.
    late_transcript: bool = True
    error: str | None = None
    # Ligação: o que o "bot" fala de volta a cada commit da pessoa.
    reply: str = "Oi! Aqui é a ZaiZai."
    received: list[dict[str, Any]] = field(default_factory=list)
    headers: dict[str, str] = field(default_factory=dict)
    audio_bytes: int = 0
    port: int = 0
    barge_in: bool = False
    # Vozes que o modelo aceita; None aceita qualquer uma.
    voices: set[str] | None = None
    voice: str | None = None
    speaking: bool = False

    def start(self) -> "FakeRealtime":
        ready = threading.Event()
        self.loop = asyncio.new_event_loop()

        async def main() -> None:
            self.closing = asyncio.Event()
            async with serve(self.handle, "127.0.0.1", 0) as server:
                self.port = server.sockets[0].getsockname()[1]
                ready.set()
                await self.closing.wait()

        self.thread = threading.Thread(target=lambda: self.loop.run_until_complete(main()), daemon=True)
        self.thread.start()
        ready.wait(5)
        return self

    def stop(self) -> None:
        self.loop.call_soon_threadsafe(self.closing.set)
        self.thread.join(5)

    @property
    def url(self) -> str:
        return f"ws://127.0.0.1:{self.port}/api-ws/v1/realtime"

    async def handle(self, socket) -> None:
        self.headers = dict(socket.request.headers)
        await socket.send(json.dumps({"type": "session.created", "session": {"id": "sess_1"}}))
        text_mode = True
        heard = 0
        self.turns = 0
        self.interrupt = asyncio.Event()
        async for raw in socket:
            event = json.loads(raw)
            self.received.append(event)
            kind = event.get("type")
            if kind == "session.update":
                text_mode = event["session"].get("modalities") == ["text"]
                chosen = event["session"].get("voice")
                if chosen is not None:
                    if self.voices is not None and chosen not in self.voices:
                        await socket.send(json.dumps({"type": "error", "error": {
                            "code": "InvalidParameter", "message": f"Invalid voice: {chosen}"}}))
                        continue
                    self.voice = chosen
            elif kind == "input_audio_buffer.append":
                size = len(base64.b64decode(event["audio"]))
                self.audio_bytes += size
                if text_mode:
                    continue
                if self.speaking:
                    # Barge-in: a pessoa fala por cima do bot.
                    self.interrupt.set()
                    continue
                heard += size
                if heard >= 16_000:  # meio segundo de fala: o VAD fecha o turno
                    heard = 0
                    self.turns += 1
                    asyncio.ensure_future(self.speak(socket, self.turns))
            elif kind == "response.create" and not text_mode:
                # Amostra de voz: lê o texto mandado em conversation.item.create.
                await socket.send(json.dumps({"type": "response.audio.delta",
                                              "delta": base64.b64encode(b"\x00\x01" * 4800).decode()}))
                await socket.send(json.dumps({"type": "response.done", "response": {"usage": {
                    "input_tokens": 40, "output_tokens": 90}}}))
            elif kind == "response.create" and text_mode:
                if self.error:
                    await socket.send(json.dumps({"type": "error", "error": {"message": self.error}}))
                    continue
                done = {"type": "response.done", "response": {"usage": {
                    "input_tokens": 120, "output_tokens": 2,
                    "input_token_details": {"text_tokens": 20, "audio_tokens": 100}}}}
                final = {"type": "conversation.item.input_audio_transcription.completed",
                         "transcript": self.transcript}
                for item in ([done, final] if self.late_transcript else [final, done]):
                    await socket.send(json.dumps(item))

    async def speak(self, socket, turn: int) -> None:
        """Ligação (server VAD): fecha a fala da pessoa e o bot responde em áudio e texto."""
        async def emit(event: dict) -> None:
            await socket.send(json.dumps(event))

        item, response = f"item_{turn}", f"resp_{turn}"
        await emit({"type": "input_audio_buffer.speech_started"})
        await emit({"type": "input_audio_buffer.speech_stopped"})
        await emit({"type": "input_audio_buffer.committed", "item_id": item})
        await emit({"type": "response.created", "response": {"id": response}})
        audio = base64.b64encode(b"\x00\x01" * 2400).decode()
        await emit({"type": "response.audio_transcript.delta", "response_id": response, "delta": self.reply})
        await emit({"type": "response.audio.delta", "response_id": response, "delta": audio})
        if self.barge_in and turn == 1:
            self.speaking = True
            await self.interrupt.wait()
            self.speaking = False
            await emit({"type": "input_audio_buffer.speech_started"})
            # Resto da resposta antiga ainda chega: a ponte tem que descartar.
            await emit({"type": "response.audio.delta", "response_id": response, "delta": audio})
        # A transcrição da pessoa chega depois da resposta começar, como na Alibaba.
        await emit({"type": "conversation.item.input_audio_transcription.completed",
                    "item_id": item, "transcript": self.transcript})
        await emit({"type": "response.done", "response": {"id": response, "usage": {
            "input_tokens": 300, "output_tokens": 150}}})
