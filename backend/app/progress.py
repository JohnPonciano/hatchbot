"""Progresso do turno (motor fase 3): lembrete quando uma etapa longa fica quieta.

O rótulo da etapa já vai ao chat ao vivo pelo StepNotifier; aqui só fica a regra
de quando repetir o aviso com o tempo decorrido, para ninguém achar que travou.
"""

REMINDER_AFTER = 20.0


def reminder_text(step: str, elapsed: float) -> str:
    return f"{step} (há {int(elapsed)}s)"


def due_for_reminder(last_publish: float, now: float, *, after: float = REMINDER_AFTER) -> bool:
    return now - last_publish >= after
