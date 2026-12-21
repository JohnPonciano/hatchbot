"""Parada rápida dos workers quando o Docker pede (SIGTERM).

No container o worker é o PID 1, e o Linux ignora o SIGTERM do PID 1 que não tem tratador: sem
isto, cada deploy esperava o Docker matar o processo. Agora o worker para de pegar trabalho,
termina o que está fazendo e sai. O que passar de GRACE é cortado, antes do limite de 10 s do Docker.
"""

import os
import signal
import threading

GRACE = 8.0


def stop_on_sigterm(grace: float = GRACE) -> threading.Event:
    """Evento que liga no SIGTERM. Chame na thread principal, antes de começar a trabalhar."""
    stop = threading.Event()

    def ask(_signum: int, _frame: object) -> None:
        # Em outras threads: o tratador interrompe a principal, que pode estar com a trava do evento.
        limit = threading.Timer(grace, os._exit, (0,))
        limit.daemon = True
        limit.start()
        threading.Thread(target=stop.set, daemon=True).start()

    signal.signal(signal.SIGTERM, ask)
    return stop
