"""Política de retry do motor (fase 3): só falha transitória, com teto e espera honesta.

Repetir cegamente é tão ruim quanto não repetir: 4xx de cliente não volta com
espera, stream que já falou com a pessoa não pode recomeçar do zero, e o teto
de tentativas protege o turno de ficar preso no provedor.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

RETRY_STATUSES = frozenset({429, 502, 503, 504})


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    base_delay: float = 0.7
    max_delay: float = 10.0


DEFAULT_POLICY = RetryPolicy()


def should_retry(
    status: int | None, attempt: int, emitted: bool, policy: RetryPolicy = DEFAULT_POLICY,
) -> bool:
    """Vale repetir? status None = erro de rede/timeout. Nada depois de texto emitido."""
    if emitted or attempt >= policy.max_attempts:
        return False
    return status is None or status in RETRY_STATUSES


def retry_after_seconds(value: str | None, *, now: datetime | None = None) -> float | None:
    """Retry-After em segundos (delta ou HTTP-date), com teto de sanidade."""
    if not value:
        return None
    text = value.strip()
    if text.isdigit():
        seconds = int(text)
    else:
        try:
            when = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
        if when is None:
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        seconds = int((when - (now or datetime.now(timezone.utc))).total_seconds())
    return float(min(max(seconds, 0), 120))


def delay_for(
    attempt: int, retry_after: float | None = None, *,
    policy: RetryPolicy = DEFAULT_POLICY, jitter: float = 0.0,
) -> float:
    """Espera antes da próxima tentativa: Retry-After manda; senão exponencial com teto."""
    if retry_after is not None:
        return min(retry_after + jitter, policy.max_delay + 5)
    exponential = policy.base_delay * (2 ** max(0, attempt - 1))
    return min(exponential + jitter, policy.max_delay)


class RetryableFailure(Exception):
    """Falha transitória de uma tentativa: o wrapper decide se repete e traduz no fim."""

    def __init__(self, status: int | None, retry_after: str | None, cause: BaseException,
                 *, unreachable: bool = False) -> None:
        super().__init__(status)
        self.status = status
        self.retry_after = retry_after
        self.cause = cause
        self.unreachable = unreachable
