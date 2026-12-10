"""Healthcheck dos workers: uma thread confirma o banco de tempos em tempos e marca um arquivo.

O Docker roda `python -m app.heartbeat`, que só olha se a marca é recente. A thread é separada do
laço principal de propósito: uma tarefa longa (modo agente, máquina de desenvolvimento) não deixa
o worker "doente", mas um processo travado ou sem banco deixa.
"""

import logging
import os
import sys
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)
FILE = Path(os.getenv("HEARTBEAT_FILE", "/tmp/zaizai-heartbeat"))
EVERY = 15
MAX_AGE = 90


def beat_once() -> bool:
    from .db import connect

    try:
        with connect() as conn:
            conn.execute("SELECT 1")
    except Exception:  # noqa: BLE001 - sem banco, a marca envelhece e o healthcheck acusa
        logger.warning("Heartbeat: banco indisponível.")
        return False
    FILE.write_text(str(time.time()))
    return True


def start() -> None:
    def loop() -> None:
        while True:
            beat_once()
            time.sleep(EVERY)

    threading.Thread(target=loop, name="heartbeat", daemon=True).start()


def healthy(max_age: float = MAX_AGE) -> bool:
    try:
        return time.time() - float(FILE.read_text()) < max_age
    except (OSError, ValueError):
        return False


if __name__ == "__main__":
    sys.exit(0 if healthy() else 1)
