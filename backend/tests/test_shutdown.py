"""No deploy o Docker manda SIGTERM: os workers saem sozinhos, sem esperar ser mortos."""

import signal
import subprocess
import sys
import time
from contextlib import suppress

import pytest

# O código 0 prova que o tratador rodou: sem ele, o processo morreria com -SIGTERM aqui e, como
# PID 1 no container, ignoraria o sinal.


def wait_ready(proc: subprocess.Popen, path) -> None:
    limit = time.monotonic() + 30
    while time.monotonic() < limit and proc.poll() is None:
        if path.exists():
            return
        time.sleep(0.1)
    raise AssertionError("O processo não ficou pronto.")


@pytest.fixture
def start():
    running = []

    def run(code: str, *args: str) -> subprocess.Popen:
        running.append(subprocess.Popen([sys.executable, "-c", code, *args]))
        return running[-1]

    yield run
    for proc in running:
        with suppress(ProcessLookupError):
            proc.kill()
        proc.wait()


@pytest.mark.parametrize("module", ["app.jobs", "app.worker"])
def test_idle_worker_leaves_on_sigterm(database, start, tmp_path, module):
    ready = tmp_path / "ready"
    # Avisa quando o laço já trabalha: é nessa hora que o tratador precisa existir.
    proc = start(
        f"""import sys, pathlib, {module} as m
original = m.process_one
def process_one(conn):
    pathlib.Path(sys.argv[1]).touch()
    return original(conn)
m.process_one = process_one
m.main()""", str(ready))
    wait_ready(proc, ready)
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(timeout=6) == 0


@pytest.mark.parametrize(("work", "finished"), [(1, True), (60, False)])
def test_current_work_gets_a_limited_time_to_finish(start, tmp_path, work, finished):
    ready, done = tmp_path / "ready", tmp_path / "done"
    proc = start(
        """import sys, time, pathlib
from app import shutdown
stop = shutdown.stop_on_sigterm(grace=3)
pathlib.Path(sys.argv[1]).touch()
while not stop.is_set():
    time.sleep(float(sys.argv[3]))
    pathlib.Path(sys.argv[2]).touch()""", str(ready), str(done), str(work))
    wait_ready(proc, ready)
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(timeout=10) == 0
    assert done.exists() is finished
