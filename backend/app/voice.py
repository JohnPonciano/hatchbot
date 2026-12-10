"""Voz: transcrição de mensagens e ligação com o modelo realtime do Alibaba Model Studio.

O navegador fala só com a nossa API; daqui sai a conexão WebSocket para a Alibaba com a chave do
servidor. Entrada: PCM16 mono 16 kHz. Saída de áudio (ligação): PCM16 mono 24 kHz. O protocolo
segue o padrão OpenAI Realtime (session.update, input_audio_buffer.*, response.*).
"""

import asyncio
import base64
import io
import json
import os
import re
import time
import unicodedata
import wave
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException

from .usage import UsageEvent

SAMPLE_RATE = 16_000
OUTPUT_RATE = 24_000
BYTES_PER_SECOND = SAMPLE_RATE * 2
TRANSCRIBE_TIMEOUT = 30.0
# Depois do response.done, a transcrição da fala às vezes ainda chega: espera um pouco por ela.
LATE_TRANSCRIPT = 4.0
CHUNK = BYTES_PER_SECOND // 2
DEFAULT_MODEL = "qwen-audio-3.0-realtime-plus"
MIN_SECONDS = 0.3
APP_NAME = "ZaiZai"
# Como o ASR costuma ouvir o nome do app.
APP_MISHEARINGS = ("jaja", "ja ja", "zai zai", "zaizai", "zay zay", "sai sai", "zaza", "jajai")
VOICE_INSTRUCTIONS = (
    f"O nome do app é {APP_NAME} (pronuncia-se zai-zai), nunca 'Jajá'. "
    "Fale em português do Brasil."
)


class VoiceError(Exception):
    """Falha com mensagem pronta para a pessoa."""


# ---------------------------------------------------------------- configuração


def enabled() -> bool:
    return os.getenv("VOICE_ENABLED", "0").strip() in {"1", "true", "on"}


def model() -> str:
    return os.getenv("VOICE_MODEL", "").strip() or DEFAULT_MODEL


def max_seconds() -> int:
    return _bounded("VOICE_MAX_SECONDS", 120, 5, 600)


def call_max_minutes() -> int:
    return _bounded("VOICE_CALL_MAX_MINUTES", 15, 1, 120)


def _bounded(name: str, default: int, low: int, high: int) -> int:
    try:
        return min(high, max(low, int(os.getenv(name, str(default)))))
    except ValueError:
        return default


def realtime_url() -> str | None:
    """VOICE_REALTIME_URL, ou derivada do host do LLM_BASE_URL quando ele é da Alibaba."""
    url = os.getenv("VOICE_REALTIME_URL", "").strip()
    if not url:
        host = (urlsplit(os.getenv("LLM_BASE_URL", "").strip()).hostname or "").lower()
        if not host.endswith("aliyuncs.com"):
            return None
        url = f"wss://{host}/api-ws/v1/realtime"
    if "model=" not in url:
        url += ("&" if "?" in url else "?") + f"model={model()}"
    return url


def api_key() -> str:
    return os.getenv("LLM_API_KEY", "").strip()


def available() -> bool:
    return enabled() and realtime_url() is not None and bool(api_key())


def unavailable_reason(allow_external_ai: bool) -> str | None:
    if not enabled():
        return "A voz está desligada neste servidor."
    if not allow_external_ai:
        return "O administrador desligou as APIs externas: a voz depende delas."
    if realtime_url() is None or not api_key():
        return "Falta configurar a voz no servidor (VOICE_REALTIME_URL e LLM_API_KEY)."
    return None


def public_config(allow_external_ai: bool) -> dict[str, Any]:
    reason = unavailable_reason(allow_external_ai)
    return {
        "enabled": reason is None, "reason": reason, "max_seconds": max_seconds(),
        "call_max_minutes": call_max_minutes(), "sample_rate": SAMPLE_RATE, "output_rate": OUTPUT_RATE,
    }


# ---------------------------------------------------------------- áudio


def read_audio(data: bytes, content_type: str) -> bytes:
    """PCM16 mono 16 kHz, vindo cru ou num WAV. Recusa o que não for isso."""
    if content_type.startswith(("audio/wav", "audio/x-wav", "audio/wave")) or data[:4] == b"RIFF":
        try:
            with wave.open(io.BytesIO(data)) as reader:
                if (reader.getnchannels(), reader.getsampwidth(), reader.getframerate()) != (1, 2, SAMPLE_RATE):
                    raise VoiceError("Mande o áudio em PCM16 mono de 16 kHz.")
                pcm = reader.readframes(reader.getnframes())
        except (wave.Error, EOFError) as exc:
            raise VoiceError("Não consegui ler esse áudio.") from exc
    else:
        pcm = data
    if len(pcm) % 2:
        pcm = pcm[:-1]
    seconds = len(pcm) / BYTES_PER_SECOND
    if seconds < MIN_SECONDS:
        raise VoiceError("O áudio ficou curto demais. Segure o botão enquanto fala.")
    if seconds > max_seconds() + 1:
        raise VoiceError(f"O áudio passou de {max_seconds()} segundos.")
    return pcm


def max_upload_bytes() -> int:
    return (max_seconds() + 1) * BYTES_PER_SECOND + 1024


# ---------------------------------------------------------------- nomes


def _plain(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in folded if not unicodedata.combining(char))


def fix_names(text: str, names: Iterable[str] = ()) -> str:
    """Troca simples de termos conhecidos: o nome do app e os nomes dos bots."""
    def swap(text: str, heard: str, right: str) -> str:
        pattern = r"(?<!\w)" + r"[\s-]*".join(re.escape(part) for part in heard.split()) + r"(?!\w)"
        plain = _plain(text)
        out, last = [], 0
        for match in re.finditer(pattern, plain):
            out.append(text[last:match.start()])
            out.append(right)
            last = match.end()
        out.append(text[last:])
        return "".join(out)

    # _plain mantém o tamanho do texto para letras latinas comuns, então os índices batem.
    if len(_plain(text)) != len(text):
        return text
    for heard in APP_MISHEARINGS:
        text = swap(text, heard, APP_NAME)
    for name in sorted({name for name in names if name}, key=len, reverse=True):
        text = swap(text, _plain(name), name)
    return text


# ---------------------------------------------------------------- realtime


@dataclass
class Usage:
    tokens_in: int = 0
    tokens_out: int = 0
    seconds: float = 0.0

    def add(self, usage: Any) -> None:
        if not isinstance(usage, dict):
            return
        self.tokens_in += _int(usage.get("input_tokens"))
        self.tokens_out += _int(usage.get("output_tokens"))
        if not usage.get("input_tokens") and not usage.get("output_tokens"):
            # Alguns servidores mandam só os detalhes de texto e áudio.
            for side, attr in (("input_token_details", "tokens_in"), ("output_token_details", "tokens_out")):
                details = usage.get(side)
                if isinstance(details, dict):
                    setattr(self, attr, getattr(self, attr)
                            + _int(details.get("text_tokens")) + _int(details.get("audio_tokens")))

    def event(self, status: int = 200) -> UsageEvent:
        return UsageEvent("alibaba_realtime", model(), status, int(self.seconds * 1000),
                          tokens_in=self.tokens_in, tokens_out=self.tokens_out)


def _int(value: Any) -> int:
    return value if isinstance(value, int) and value > 0 else 0


@asynccontextmanager
async def session() -> AsyncIterator[ClientConnection]:
    url = realtime_url()
    if url is None or not api_key():
        raise VoiceError("Falta configurar a voz no servidor.")
    try:
        async with connect(
            url, additional_headers={"Authorization": f"Bearer {api_key()}"},
            open_timeout=10, close_timeout=3, max_size=8 * 1024 * 1024,
        ) as socket:
            first = await _receive(socket, 10)
            if first.get("type") == "error":
                raise VoiceError(_error_text(first))
            yield socket
    except (OSError, WebSocketException, TimeoutError) as exc:
        raise VoiceError("Não consegui falar com o serviço de voz. Tente de novo.") from exc


async def _receive(socket: ClientConnection, timeout: float) -> dict[str, Any]:
    raw = await asyncio.wait_for(socket.recv(), timeout)
    try:
        event = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return event if isinstance(event, dict) else {}


def _error_text(event: dict[str, Any]) -> str:
    error = event.get("error")
    detail = error.get("message") if isinstance(error, dict) else None
    return f"O serviço de voz recusou: {str(detail)[:200]}" if detail else "O serviço de voz recusou o pedido."


async def send(socket: ClientConnection, event: dict[str, Any]) -> None:
    await socket.send(json.dumps(event))


async def append_audio(socket: ClientConnection, pcm: bytes) -> None:
    for start in range(0, len(pcm), CHUNK):
        await send(socket, {
            "type": "input_audio_buffer.append",
            "audio": base64.b64encode(pcm[start:start + CHUNK]).decode(),
        })


@dataclass
class Transcript:
    text: str
    usage: Usage = field(default_factory=Usage)


async def transcribe(pcm: bytes, names: Iterable[str] = ()) -> Transcript:
    """Só transcreve: sessão em texto, sem detecção de turno, um commit e um response.create."""
    started = time.monotonic()
    usage = Usage()
    try:
        async with asyncio.timeout(TRANSCRIBE_TIMEOUT):
            async with session() as socket:
                await send(socket, {"type": "session.update", "session": {
                    "modalities": ["text"], "turn_detection": None, "input_audio_format": "pcm16",
                    "instructions": VOICE_INSTRUCTIONS + " Você só transcreve: responda apenas 'ok'.",
                }})
                await append_audio(socket, pcm)
                await send(socket, {"type": "input_audio_buffer.commit"})
                await send(socket, {"type": "response.create"})
                text: str | None = None
                done_at: float | None = None
                while text is None:
                    wait = TRANSCRIBE_TIMEOUT if done_at is None else LATE_TRANSCRIPT - (time.monotonic() - done_at)
                    if wait <= 0:
                        break
                    try:
                        event = await _receive(socket, wait)
                    except TimeoutError:
                        if done_at is not None:
                            break
                        raise
                    kind = event.get("type")
                    if kind == "error":
                        raise VoiceError(_error_text(event))
                    if kind == "conversation.item.input_audio_transcription.completed":
                        text = str(event.get("transcript") or "").strip()
                    elif kind == "conversation.item.input_audio_transcription.failed":
                        raise VoiceError("Não consegui transcrever esse áudio.")
                    elif kind == "response.done":
                        response = event.get("response")
                        usage.add(response.get("usage") if isinstance(response, dict) else None)
                        done_at = time.monotonic()
    except TimeoutError as exc:
        raise VoiceError("A transcrição demorou demais. Tente de novo com um áudio mais curto.") from exc
    finally:
        usage.seconds = time.monotonic() - started
    if not text:
        raise VoiceError("Não entendi nada no áudio. Tente falar mais perto do microfone.")
    return Transcript(fix_names(text, names), usage)
