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
        async for raw in socket:
            event = json.loads(raw)
            self.received.append(event)
            kind = event.get("type")
            if kind == "session.update":
                text_mode = event["session"].get("modalities") == ["text"]
            elif kind == "input_audio_buffer.append":
                self.audio_bytes += len(base64.b64decode(event["audio"]))
            elif kind == "input_audio_buffer.commit" and not text_mode:
                await self.speak(socket)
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

    async def speak(self, socket) -> None:
        """Ligação: a pessoa terminou de falar (commit); o bot responde em áudio e texto."""
        await socket.send(json.dumps({"type": "input_audio_buffer.speech_started"}))
        await socket.send(json.dumps({"type": "conversation.item.input_audio_transcription.completed",
                                      "transcript": self.transcript}))
        await socket.send(json.dumps({"type": "response.audio_transcript.delta", "delta": self.reply}))
        await socket.send(json.dumps({"type": "response.audio.delta",
                                      "delta": base64.b64encode(b"\x00\x01" * 2400).decode()}))
        await socket.send(json.dumps({"type": "response.done", "response": {"usage": {
            "input_tokens": 300, "output_tokens": 150}}}))
