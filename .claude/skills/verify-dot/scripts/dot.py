#!/usr/bin/env python3
"""Sobe, confere e derruba uma instância descartável do Dot, sem Docker. Só usa a stdlib.

    dot.py up [--browser]   banco novo, migrações, seed, API, workers e interface
    dot.py doctor           confere se vale a pena usar a instância (só leitura)
    dot.py down             derruba só o que este script subiu; as evidências ficam
    dot.py test [N]         suíte do backend em N partes paralelas, um banco por parte

DOT_SLOT=1..9 desloca as portas e a pasta, para rodar mais de uma instância.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
SLOT = int(os.getenv("DOT_SLOT", "0"))
HOME = Path(os.getenv("DOT_VERIFY_HOME", "/var/tmp/dot-verify")) / str(SLOT)
VENVS = HOME.parent / "venvs"
STATE = HOME / "state.json"
PG_PORT, API_PORT, WEB_PORT, BROWSER_PORT = (base + SLOT for base in (18432, 18000, 18100, 18200))
PASSWORD = "dot-demo-local"
# O Playwright do serviço de navegador precisa casar com o Chromium instalado na máquina.
BROWSER_PLAYWRIGHT = os.getenv("DOT_VERIFY_PLAYWRIGHT", "1.65.3")


def fail(message: str) -> None:
    sys.exit(f"ERRO: {message}")


def pg_bin(name: str) -> str:
    found = sorted(Path("/usr/lib/postgresql").glob(f"*/bin/{name}"))
    path = str(found[-1]) if found else shutil.which(name)
    if not path:
        fail(f"{name} não encontrado. Instale o PostgreSQL 16.")
    return path


def as_postgres(command: list[str]) -> list[str]:
    # O PostgreSQL se recusa a rodar como root.
    return ["runuser", "-u", "postgres", "--", *command] if os.geteuid() == 0 else command


def quiet(command: list[str], **kwargs) -> None:
    result = subprocess.run(command, capture_output=True, text=True, **kwargs)
    if result.returncode:
        fail(f"{' '.join(command)}\n{result.stdout[-2000:]}{result.stderr[-2000:]}")


def venv(name: str, packages: list[str]) -> str:
    """Cria o ambiente uma vez e reinstala só quando a lista de pacotes muda."""
    folder = VENVS / name
    python = folder / "bin" / "python"
    wanted = "\n".join(
        Path(item).read_text() if item.endswith(".txt") else item for item in packages if item != "-r"
    )
    stamp = folder / "packages"
    if stamp.exists() and stamp.read_text() == wanted:
        return str(python)
    VENVS.mkdir(parents=True, exist_ok=True)
    if shutil.which("uv"):
        quiet(["uv", "venv", "-q", "--clear", "-p", "3.12", str(folder)])
        quiet(["uv", "pip", "install", "-q", "-p", str(python), *packages])
    else:
        quiet(["python3.12", "-m", "venv", "--clear", str(folder)])
        quiet([str(python), "-m", "pip", "install", "-q", *packages])
    stamp.write_text(wanted)
    return str(python)


def backend_python() -> str:
    folder = REPO / "backend"
    return venv("backend", ["-r", str(folder / "requirements.txt"), "-r", str(folder / "requirements-dev.txt")])


def start_postgres(home: Path, port: int) -> None:
    data = home / "pg"
    home.mkdir(parents=True, exist_ok=True)
    os.chmod(home, 0o755)
    data.mkdir(mode=0o700)
    if os.geteuid() == 0:
        shutil.chown(data, "postgres", "postgres")
    # UTF-8 explícito: num sistema com locale C o banco nasce SQL_ASCII e as migrações falham.
    quiet(as_postgres([pg_bin("initdb"), "-D", str(data), "-A", "trust", "-U", "dot", "-E", "UTF8", "--locale=C.UTF-8"]))
    options = (
        f"-p {port} -k {data} -c listen_addresses=127.0.0.1 -c fsync=off "
        "-c max_connections=200 -c max_locks_per_transaction=256"
    )
    # stdout solto: o servidor herdaria o pipe e o pg_ctl nunca pareceria terminar.
    done = subprocess.run(
        as_postgres([pg_bin("pg_ctl"), "-D", str(data), "-o", options, "-l", str(data / "server.log"), "-w", "start"]),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    if done.returncode:
        fail(f"PostgreSQL não subiu na porta {port}. Veja {data}/server.log")


def stop_postgres(home: Path) -> None:
    data = home / "pg"
    if (data / "postmaster.pid").exists():
        subprocess.run(as_postgres([pg_bin("pg_ctl"), "-D", str(data), "-m", "fast", "-w", "stop"]), capture_output=True)
    shutil.rmtree(data, ignore_errors=True)


def create_database(port: int, name: str) -> str:
    quiet([pg_bin("createdb"), "-h", "127.0.0.1", "-p", str(port), "-U", "dot", name])
    return f"postgresql://dot@127.0.0.1:{port}/{name}"


def get(url: str, timeout: float = 2) -> tuple[int, str]:
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=timeout) as reply:
            return reply.status, reply.read().decode(errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except (OSError, urllib.error.URLError):
        return 0, ""


def alive(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def load() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def up(with_browser: bool) -> None:
    if load():
        fail(f"já existe uma instância em {HOME}. Use `doctor`, `down` ou outro DOT_SLOT.")
    if not (REPO / "frontend/node_modules").exists():
        quiet(["npm", "ci", "--silent"], cwd=REPO / "frontend")
    python = backend_python()
    HOME.mkdir(parents=True, exist_ok=True)
    state: dict = {"repo": str(REPO), "pids": {}}
    STATE.write_text(json.dumps(state))

    def spawn(name: str, command: list[str], folder: Path, env: dict[str, str]) -> None:
        with open(HOME / f"{name}.log", "w") as log:
            process = subprocess.Popen(
                command, cwd=folder, env=env, stdout=log, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, start_new_session=True,
            )
        state["pids"][name] = process.pid
        STATE.write_text(json.dumps(state))

    start_postgres(HOME, PG_PORT)
    env = {
        **os.environ,
        "DATABASE_URL": create_database(PG_PORT, "dot"),
        "LLM_PROVIDER": "mock", "DOT_DEMO_MODE": "1", "DEMO_PASSWORD": PASSWORD,
        "DOT_INTEGRATIONS_KEY_FILE": str(HOME / "secrets/integrations.key"),
        "BROWSER_URL": f"http://127.0.0.1:{BROWSER_PORT}", "BROWSER_TOKEN": "dot-verify",
        "BROWSER_SUPERVISOR_URL": "", "WORKSTATION_URL": "",
        # Falsos: bastam para os cartões de acesso ao Google. O login de verdade não funciona aqui.
        "GOOGLE_CLIENT_ID": "dot-verify", "GOOGLE_CLIENT_SECRET": "dot-verify",
        "GOOGLE_REDIRECT_URI": f"http://127.0.0.1:{WEB_PORT}/api/plugins/google/callback",
        "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
        "PYTHONUNBUFFERED": "1",
    }
    backend = REPO / "backend"
    quiet([python, "-m", "app.bootstrap"], cwd=backend, env=env)
    spawn("api", [python, "-m", "uvicorn", "app.api:app", "--host", "127.0.0.1", "--port", str(API_PORT)], backend, env)
    for name, module in (("worker", "app.worker"), ("agent-worker", "app.jobs")):
        spawn(name, [python, "-m", module], backend, {**env, "HEARTBEAT_FILE": str(HOME / f"{name}.beat")})
    spawn(
        "web", ["node", "node_modules/vite/bin/vite.js", "--host", "127.0.0.1", "--port", str(WEB_PORT), "--strictPort"],
        REPO / "frontend", {**env, "DOT_API_URL": f"http://127.0.0.1:{API_PORT}"},
    )
    if with_browser:
        service = venv("browser", [f"playwright=={BROWSER_PLAYWRIGHT}", "fastapi==0.115.12", "uvicorn==0.34.2", "websockets==15.0.1"])
        spawn(
            "browser", [service, "-m", "uvicorn", "service:app", "--host", "127.0.0.1", "--port", str(BROWSER_PORT)],
            REPO / "browser", {**env, "PROFILE_DIR": str(HOME / "profiles")},
        )
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if not problems():
            print(f"Pronto: http://127.0.0.1:{WEB_PORT}  (ana@demo.local / {PASSWORD})\nLogs: {HOME}/*.log")
            return
        time.sleep(0.5)
    fail("não ficou pronta em 60 s: " + "; ".join(problems()) + f". Logs em {HOME}. Rode `down` antes de tentar de novo.")


def problems() -> list[str]:
    state = load()
    if not state:
        return [f"nenhuma instância em {HOME}"]
    found = []
    if state["repo"] != str(REPO):
        found.append(f"a instância é de outro checkout: {state['repo']}")
    found += [f"{name} morreu (veja {HOME}/{name}.log)" for name, pid in state["pids"].items() if not alive(pid)]
    status, body = get(f"http://127.0.0.1:{WEB_PORT}/api/health")
    if status != 200 or '"ok"' not in body:
        found.append(f"/api/health pela interface respondeu {status or 'nada'}")
    for name in ("worker", "agent-worker"):
        beat = HOME / f"{name}.beat"
        if not beat.exists() or time.time() - float(beat.read_text()) > 60:
            found.append(f"{name} sem sinal recente do banco")
    if "browser" in state["pids"] and get(f"http://127.0.0.1:{BROWSER_PORT}/health")[0] != 200:
        found.append("serviço de navegador não responde")
    return found


def doctor() -> None:
    found = problems()
    for name in load().get("pids", {}):
        log = HOME / f"{name}.log"
        text = log.read_text(errors="replace")
        for needle in ("Traceback", "transação implícita aberta"):
            if needle in text:
                print(f"aviso: '{needle}' em {log}")
    if found:
        fail("; ".join(found))
    print(f"ok: http://127.0.0.1:{WEB_PORT} serve {REPO}")


def down() -> None:
    pids = load().get("pids", {})
    for sent in (signal.SIGTERM, signal.SIGKILL):
        for pid in pids.values():
            if alive(pid):
                try:
                    os.killpg(pid, sent)
                except ProcessLookupError:
                    pass
        deadline = time.monotonic() + 8
        while any(alive(pid) for pid in pids.values()) and time.monotonic() < deadline:
            time.sleep(0.1)
    stop_postgres(HOME)
    shutil.rmtree(HOME, ignore_errors=True)
    print(f"Derrubada. Evidências continuam em {REPO}/.verify/")


def test(parts: int) -> None:
    python, home, port = backend_python(), HOME.parent / f"test-{SLOT}", PG_PORT + 50
    stop_postgres(home)
    start_postgres(home, port)
    files = sorted((REPO / "backend/tests").glob("test_*.py"), key=lambda path: -path.stat().st_size)
    running = []
    try:
        for part in range(parts):
            log = home / f"part{part}.log"
            # Um banco por parte: NOTIFY e advisory locks valem para o banco inteiro.
            env = {**os.environ, "TEST_DATABASE_URL": create_database(port, f"part{part}")}
            with open(log, "w") as out:
                running.append((log, subprocess.Popen(
                    [python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--maxfail=50", *map(str, files[part::parts])],
                    cwd=REPO / "backend", env=env, stdout=out, stderr=subprocess.STDOUT,
                )))
        codes = [process.wait() for _, process in running]
        for log, _ in running:
            lines = log.read_text(errors="replace").splitlines()
            print("\n".join(line for line in lines if line.startswith(("FAILED", "ERROR"))) or lines[-1])
    finally:
        for _, process in running:
            if process.poll() is None:
                process.kill()
        stop_postgres(home)
    if any(codes):
        fail(f"testes falharam. Logs em {home}/part*.log")


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "up":
        up("--browser" in sys.argv)
    elif command == "doctor":
        doctor()
    elif command == "down":
        down()
    elif command == "test":
        test(int(sys.argv[2]) if len(sys.argv) > 2 else min(4, os.cpu_count() or 1))
    else:
        sys.exit(__doc__)
