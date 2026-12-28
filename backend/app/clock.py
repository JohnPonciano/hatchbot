"""A data de hoje para os bots. Sem ela, o modelo chuta o dia da semana."""

from datetime import datetime
from zoneinfo import ZoneInfo

from .usage import TIMEZONE

WEEKDAYS = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")


def today(now: datetime | None = None) -> str:
    """Ex.: "segunda-feira, 28/12/2026"."""
    local = (now or datetime.now(ZoneInfo(TIMEZONE))).astimezone(ZoneInfo(TIMEZONE))
    return f"{WEEKDAYS[local.weekday()]}, {local:%d/%m/%Y}"


def now_text(now: datetime | None = None) -> str:
    local = (now or datetime.now(ZoneInfo(TIMEZONE))).astimezone(ZoneInfo(TIMEZONE))
    return f"{today(local)}, {local:%H:%M} (fuso {TIMEZONE})"
