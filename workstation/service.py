"""Máquina de desenvolvimento dos bots.

Cada bot tem uma pasta própria em /work/<bot_id>, de um usuário Linux só dele (0700): os
arquivos persistem no volume e um bot não lê os do outro. O agente de código (Claude Code ou
Codex) roda com esse usuário, sem privilégios e com saída para a internet só pelo proxy HTTPS.

O token do GitHub nunca chega ao agente. Clone, fetch e push com token rodam num espelho bare
do gerenciador (/work/.mirrors, só leitura para o bot). O agente controla o repositório de
trabalho, então o gerenciador nunca roda git com token lá dentro: para subir, ele busca a
branch do bot para o espelho rodando o upload-pack com o usuário do bot e só então faz o push.
"""

import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import uuid
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger("workstation")
WORK_DIR = Path(os.getenv("WORK_DIR", "/work"))
UID_BASE = 20000
UID_LIMIT = 29999
MAX_JOBS = int(os.getenv("WORKSTATION_MAX_JOBS", "2"))
JOB_TIMEOUT = int(os.getenv("WORKSTATION_JOB_TIMEOUT", "1800"))
MAX_MB = int(os.getenv("WORKSTATION_MAX_MB", "4096"))
EGRESS = os.getenv("WORKSTATION_EGRESS_PROXY", "")
DEMO = os.getenv("WORKSTATION_DEMO", "") == "1"
# Só a demo local troca o GitHub por repositórios em disco.
GIT_BASE = (os.getenv("WORKSTATION_GIT_BASE", "") if DEMO else "") or "https://github.com"
REPO = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$")
LOG_LINES = 200
SAFE_PATH = "/usr/local/bin:/usr/bin:/bin"
AGENTS = {
    "claude": ["claude", "-p", "{prompt}", "--dangerously-skip-permissions", "--output-format", "text"],
    "codex": ["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "--skip-git-repo-check",
              "{prompt}"],
    # Qwen Code: fala com qualquer API compatível com OpenAI (o Alibaba Model Studio do servidor).
    "qwen": ["qwen", "-p", "{prompt}", "--yolo"],
    # OpenCode headless: servidor privado por job, permissões negadas na config gerada por bot.
    "opencode": ["opencode", "run", "--standalone", "--auto", "{prompt}"],
}
# Espaço de trabalho sem GitHub: um repositório git local na pasta da máquina, que fica guardado.
LOCAL = "workspace"
# git do gerenciador: sem config global/do sistema, sem hooks e sem ajudantes de credencial.
ROOT_GIT = [
    "git", "-c", "core.hooksPath=/dev/null", "-c", "credential.helper=", "-c", "core.fsmonitor=false",
    "-c", "protocol.file.allow=always",
]

ids_lock = threading.Lock()
machine_locks: dict[str, threading.Lock] = {}
jobs: dict[str, "Job"] = {}
running = threading.Semaphore(MAX_JOBS)


class Problem(Exception):
    pass


def token_ok(value: str | None) -> bool:
    expected = os.getenv("WORKSTATION_TOKEN", "")
    return bool(expected) and secrets.compare_digest(value or "", expected)


def require_token(value: str | None) -> None:
    if not token_ok(value):
        raise HTTPException(401, "Token inválido.")


def valid_branch(name: str) -> bool:
    return (
        bool(BRANCH.fullmatch(name)) and ".." not in name and "//" not in name and "@{" not in name
        and not name.endswith((".", "/", ".lock")) and not any(part.startswith(".") for part in name.split("/"))
    )


# ---------------------------------------------------------------- usuários e pastas


def ids_file() -> Path:
    return WORK_DIR / ".uids.json"


def uid_for(key: str, *, create: bool = True) -> int | None:
    """Um uid fixo por bot, guardado no volume para sobreviver a reinícios."""
    with ids_lock:
        WORK_DIR.mkdir(parents=True, exist_ok=True)
        path = ids_file()
        table: dict[str, int] = json.loads(path.read_text()) if path.exists() else {}
        if key in table or not create:
            return table.get(key)
        used = set(table.values())
        uid = next((value for value in range(UID_BASE, UID_LIMIT) if value not in used), None)
        if uid is None:
            raise Problem("Limite de máquinas atingido.")
        table[key] = uid
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(table))
        temporary.replace(path)
        return uid


def home(key: str) -> Path:
    return WORK_DIR / str(UUID(key))


def mirror(key: str) -> Path:
    return WORK_DIR / ".mirrors" / f"{UUID(key)}.git"


def prepare_dirs(key: str, uid: int) -> Path:
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(WORK_DIR, 0o711)
    folder = home(key)
    folder.mkdir(exist_ok=True)
    os.chown(folder, uid, uid)
    os.chmod(folder, 0o700)
    mirrors = WORK_DIR / ".mirrors"
    mirrors.mkdir(exist_ok=True)
    os.chmod(mirrors, 0o711)
    return folder


def disk_mb(folder: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(folder):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total // (1024 * 1024)


# ---------------------------------------------------------------- execução


def system_gitconfig() -> Path:
    """Config de sistema do git dos bots (do root): aceita ler os espelhos, que são do root.

    Fica no ambiente e não em -c porque o git limpa -c ao abrir o upload-pack local.
    """
    path = WORK_DIR / ".gitconfig"
    # "*" vale só para o usuário do bot, que de todo modo só lê o que as permissões deixam.
    text = "[safe]\n\tdirectory = *\n"
    if not path.exists() or path.read_text() != text:
        path.write_text(text)
        os.chmod(path, 0o644)
    return path


def sandbox_env(folder: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {
        "HOME": str(folder), "PATH": SAFE_PATH, "LANG": "C.UTF-8", "TERM": "dumb", "CI": "1",
        "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_SYSTEM": str(system_gitconfig()),
    }
    if EGRESS:
        env.update({"HTTPS_PROXY": EGRESS, "https_proxy": EGRESS, "HTTP_PROXY": EGRESS, "http_proxy": EGRESS})
    return {**env, **(extra or {})}


def as_bot(uid: int, command: list[str]) -> list[str]:
    return [
        "prlimit", "--nproc=512", "--nofile=4096", f"--fsize={2 * 1024 ** 3}", "--",
        "setpriv", f"--reuid={uid}", f"--regid={uid}", "--clear-groups", "--no-new-privs", "--",
        *command,
    ]


def run(command: list[str], *, env: dict[str, str], cwd: Path | None = None, timeout: int = 300,
        log: "deque[str] | None" = None, check: bool = True) -> str:
    try:
        process = subprocess.Popen(
            command, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, text=True, errors="replace", start_new_session=True,
        )
    except OSError as exc:
        raise Problem(f"Não consegui rodar {command[0]}.") from exc
    output: list[str] = []
    deadline = time.monotonic() + timeout
    timer = threading.Timer(timeout, lambda: kill(process))
    timer.start()
    try:
        assert process.stdout is not None
        for line in process.stdout:
            line = line.rstrip("\n")[:2000]
            output.append(line)
            if log is not None:
                log.append(line)
        process.wait()
    finally:
        timer.cancel()
    if time.monotonic() >= deadline:
        raise Problem("O tempo limite da tarefa acabou.")
    if check and process.returncode != 0:
        tail = "\n".join(output[-8:])
        raise Problem(f"{' '.join(command[:2])} falhou: {tail}"[:800])
    return "\n".join(output)


def kill(process: subprocess.Popen) -> None:
    try:
        os.killpg(process.pid, 9)
    except OSError:
        pass


def github_url(repo: str) -> str:
    return f"{GIT_BASE.rstrip('/')}/{repo}.git"


def root_env(token: str = "") -> dict[str, str]:
    env = {
        "PATH": SAFE_PATH, "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0", "LANG": "C.UTF-8",
    }
    if token:
        env.update({"GIT_ASKPASS": "/usr/local/bin/zz-askpass", "ZZ_GIT_TOKEN": token})
    if EGRESS:
        env.update({"HTTPS_PROXY": EGRESS, "https_proxy": EGRESS})
    return env


def sync_mirror(key: str, uid: int, repo: str, token: str, log: "deque[str]") -> Path:
    """Traz o GitHub para o espelho do gerenciador. O bot só pode ler."""
    path = mirror(key)
    url = github_url(repo)
    if not (path / "HEAD").exists():
        log.append(f"$ git clone --bare {repo}")
        run([*ROOT_GIT, "clone", "--bare", "--quiet", url, str(path)], env=root_env(token), timeout=600)
    else:
        run([*ROOT_GIT, "-C", str(path), "remote", "set-url", "origin", url], env=root_env())
        log.append(f"$ git fetch {repo}")
        run([*ROOT_GIT, "-C", str(path), "fetch", "--quiet", "--prune", "origin",
             "+refs/heads/*:refs/heads/*"], env=root_env(token), timeout=600)
    # Dono root e grupo do bot: ele lê, não escreve.
    for root, dirs, files in os.walk(path):
        for name in [*dirs, *files]:
            os.chown(os.path.join(root, name), 0, uid, follow_symlinks=False)
        os.chown(root, 0, uid)
        os.chmod(root, 0o750)
    return path


def workdir(key: str, repo: str) -> Path:
    return home(key) / (repo.split("/")[1] if repo else LOCAL)


def _safe_dir(path: Path, uid: int) -> None:
    """Diretório do bot sem seguir symlink: o agente roda antes e pode plantar um (chamado como root)."""
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        path.unlink()
    if not path.exists():
        path.mkdir()
    os.chown(path, uid, uid)


def _safe_write(path: Path, uid: int, data: str) -> None:
    """Escreve como root sem seguir symlink plantado pelo agente: remove o link e cria com O_EXCL."""
    if path.is_symlink() or path.exists():
        path.unlink()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(data)
        os.fchown(handle.fileno(), uid, uid)


def qwen_settings(folder: Path, uid: int) -> None:
    """Qwen Code sem perguntas: autenticação pela API compatível com OpenAI das variáveis."""
    config = folder / ".qwen"
    _safe_dir(config, uid)
    _safe_write(config / "settings.json", uid, json.dumps({
        "selectedAuthType": "openai",
        "security": {"auth": {"selectedType": "openai"}},
        "usageStatisticsEnabled": False,
        "privacy": {"usageStatisticsEnabled": False},
    }))


def opencode_settings(folder: Path, uid: int, base_url: str, model: str) -> None:
    """OpenCode sem perguntas e sem push: provider do servidor, chave só pela env, modelo travado."""
    base = base_url.strip().rstrip("/")
    if base.endswith("/chat/completions"):
        base = base.removesuffix("/chat/completions")
    model_id = model.strip()
    if not base or not model_id:
        raise Problem("Configure a IA do servidor (LLM_BASE_URL e LLM_MODEL_CODE/LLM_MODEL) "
                      "para o OpenCode.")
    _safe_dir(folder / ".config", uid)
    config = folder / ".config" / "opencode"
    _safe_dir(config, uid)
    path = config / "opencode.json"
    _safe_write(path, uid, json.dumps({
        "$schema": "https://opencode.ai/config.json",
        "model": f"zaizai/{model_id}",
        "update": "disable",
        "snapshots": False,
        "providers": {
            "zaizai": {
                "name": "ZaiZai (servidor)",
                "env": ["ZAIZAI_API_KEY"],
                "package": "@opencode/ai/providers/openai-compatible",
                "settings": {"baseURL": base},
                "models": {model_id: {}},
            }
        },
        "permissions": [
            {"action": "shell", "resource": "git push *", "effect": "deny"},
            {"action": "read", "resource": "*.env", "effect": "deny"},
            {"action": "read", "resource": "*.env.*", "effect": "deny"},
            {"action": "read", "resource": "*.env.example", "effect": "allow"},
            {"action": "external_directory", "resource": "*", "effect": "deny"},
        ],
    }, ensure_ascii=False, indent=2))


def bot_git(uid: int, folder: Path, args: list[str], *, cwd: Path, log: "deque[str] | None" = None) -> str:
    return run(as_bot(uid, ["git", *args]), env=sandbox_env(folder), cwd=cwd, log=log)


# ---------------------------------------------------------------- tarefas


class JobInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repo: str = Field(max_length=201)
    base: str = Field(max_length=100)
    branch: str = Field(max_length=100)
    goal: str = Field(min_length=1, max_length=4000)
    agent: Literal["opencode", "claude", "codex", "qwen", "demo"]
    agent_key: str = Field(default="", max_length=4096, repr=False)
    # Qwen Code: endereço e modelo da API compatível com OpenAI.
    agent_base_url: str = Field(default="", max_length=300)
    agent_model: str = Field(default="", max_length=120)
    timeout: int | None = Field(default=None, ge=30, le=7200)
    github_token: str = Field(default="", max_length=4096, repr=False)
    author: str = Field(default="ZaiZai", max_length=60)


class PushInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repo: str = Field(max_length=201)
    branch: str = Field(max_length=100)
    target: str = Field(max_length=100)
    github_token: str = Field(default="", max_length=4096, repr=False)


class Job:
    def __init__(self, key: str, payload: JobInput) -> None:
        self.id = uuid.uuid4().hex
        self.key = key
        self.payload = payload
        self.state = "queued"
        self.step = "Na fila"
        self.log: deque[str] = deque(maxlen=LOG_LINES)
        self.result: dict[str, Any] | None = None
        self.error: str | None = None
        self.started = time.time()

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id, "state": self.state, "step": self.step, "log": list(self.log)[-40:],
            "result": self.result, "error": self.error,
        }


def check_inputs(repo: str, *branches: str) -> None:
    if repo == "":
        # Espaço de trabalho local: só os nomes de branch importam.
        repo = "local/workspace"
    if not REPO.fullmatch(repo) or any(part.startswith(".") for part in repo.split("/")):
        raise Problem("Repositório inválido. Use dono/nome.")
    if any(not valid_branch(branch) for branch in branches):
        raise Problem("Nome de branch inválido.")


def prompt_for(payload: JobInput) -> str:
    if not payload.repo:
        return (
            f"Você trabalha na pasta de trabalho da empresa (um repositório git local). Tarefa: {payload.goal}\n\n"
            "Crie ou altere os arquivos necessários com cuidado e organize-os em pastas claras. Se "
            "houver testes leves, rode-os. Não use git push. No fim, escreva um resumo curto do que "
            "fez, de quais arquivos criou ou mudou e do que testou."
        )
    return (
        f"Você trabalha no repositório {payload.repo}, na branch {payload.branch} (criada a partir "
        f"de {payload.base}). Tarefa: {payload.goal}\n\n"
        "Implemente a mudança com cuidado, seguindo o estilo do projeto. Se houver testes leves, "
        "rode-os. Não faça push nem mude de branch: o ZaiZai mostra o resultado e pede aprovação "
        "antes de subir. No fim, escreva um resumo curto do que mudou e do que testou."
    )


def demo_agent(payload: JobInput) -> list[str]:
    script = (
        "import pathlib,sys; p=pathlib.Path('ZAIZAI.md'); "
        "p.write_text((p.read_text() if p.exists() else '# Feito pelo ZaiZai\\n') + '\\n- ' + sys.argv[1] + '\\n'); "
        "print('Li o projeto e anotei a tarefa em ZAIZAI.md.'); print('Resumo: tarefa de demonstração registrada.')"
    )
    return ["python3", "-c", script, payload.goal[:300]]


def execute(job: Job) -> None:
    payload = job.payload
    lock = machine_locks.setdefault(job.key, threading.Lock())
    if not lock.acquire(blocking=False):
        job.state, job.error = "error", "Este bot já está trabalhando em outra tarefa."
        return
    try:
        with running:
            job.state = "running"
            check_inputs(payload.repo, payload.base, payload.branch)
            if payload.agent == "demo" and not DEMO:
                raise Problem("O agente de demonstração só existe no modo demo.")
            uid = uid_for(job.key)
            assert uid is not None
            folder = prepare_dirs(job.key, uid)
            if disk_mb(folder) > MAX_MB:
                raise Problem(f"A máquina passou de {MAX_MB} MB. Limpe arquivos ou apague a máquina.")
            author = re.sub(r"[^\w .-]", "", payload.author)[:60] or "ZaiZai"
            identity = ["-c", f"user.name={author}", "-c", "user.email=bot@zaizai.local"]
            code = workdir(job.key, payload.repo)
            if not payload.repo:
                # Pasta de trabalho da empresa: um git local que guarda o histórico de cada tarefa.
                job.step = "Abrindo a pasta de trabalho"
                if not (code / ".git").exists():
                    bot_git(uid, folder, ["init", "--quiet", "-b", payload.base, str(code)], cwd=folder, log=job.log)
                    bot_git(uid, folder, [*identity, "commit", "--quiet", "--allow-empty", "-m",
                                          "Pasta de trabalho do ZaiZai"], cwd=code)
                if bot_git(uid, folder, ["status", "--porcelain"], cwd=code).strip():
                    bot_git(uid, folder, ["add", "-A"], cwd=code)
                    bot_git(uid, folder, [*identity, "commit", "--quiet", "--no-verify", "-m",
                                          "ZaiZai: alterações soltas"], cwd=code)
                head_before = bot_git(uid, folder, ["rev-parse", "HEAD"], cwd=code).strip()
                base_ref = head_before
            else:
                job.step = "Baixando o repositório"
                source = sync_mirror(job.key, uid, payload.repo, payload.github_token, job.log)
                if not (code / ".git").exists():
                    bot_git(uid, folder, ["clone", "--quiet", f"file://{source}", str(code)], cwd=folder, log=job.log)
                bot_git(uid, folder, ["remote", "set-url", "origin", f"file://{source}"], cwd=code)
                bot_git(uid, folder, ["fetch", "--quiet", "--prune", "origin"], cwd=code, log=job.log)
                # Sobras de uma tarefa anterior ficam guardadas num stash, nunca apagadas.
                if bot_git(uid, folder, ["status", "--porcelain"], cwd=code).strip():
                    bot_git(uid, folder, ["stash", "push", "--include-untracked", "--quiet", "-m", "zaizai: sobras"], cwd=code)
                    job.log.append("Guardei alterações soltas num stash antes de começar.")
                exists = bot_git(uid, folder, ["ls-remote", "--heads", "origin", payload.branch], cwd=code).strip()
                start = f"origin/{payload.branch}" if exists else f"origin/{payload.base}"
                bot_git(uid, folder, ["checkout", "--quiet", "-B", payload.branch, start], cwd=code, log=job.log)
                head_before = bot_git(uid, folder, ["rev-parse", "HEAD"], cwd=code).strip()
                base_ref = f"origin/{payload.base}"

            job.step = "Programando"
            if payload.agent == "demo":
                command = demo_agent(payload)
                extra: dict[str, str] = {}
            else:
                command = [part.replace("{prompt}", prompt_for(payload)) for part in AGENTS[payload.agent]]
                key = payload.agent_key
                if payload.agent == "claude":
                    extra = {"ANTHROPIC_API_KEY": key}
                elif payload.agent == "qwen":
                    qwen_settings(folder, uid)
                    extra = {"OPENAI_API_KEY": key, "OPENAI_BASE_URL": payload.agent_base_url,
                             "OPENAI_MODEL": payload.agent_model, "NO_UPDATE_NOTIFIER": "1",
                             "NO_BROWSER": "1"}
                elif payload.agent == "opencode":
                    opencode_settings(folder, uid, payload.agent_base_url, payload.agent_model)
                    extra = {"ZAIZAI_API_KEY": key}
                else:
                    extra = {"OPENAI_API_KEY": key, "CODEX_API_KEY": key}
            job.log.append(f"$ {payload.agent} …")
            # check=True: agente que sai com erro vira erro no cartão, nunca "Pronto" (EXEC-1).
            output = run(as_bot(uid, command), env=sandbox_env(folder, extra), cwd=code,
                         timeout=payload.timeout or JOB_TIMEOUT, log=job.log)

            job.step = "Salvando o trabalho"
            bot_git(uid, folder, ["add", "-A"], cwd=code)
            if bot_git(uid, folder, ["status", "--porcelain"], cwd=code).strip():
                message = f"ZaiZai: {payload.goal.splitlines()[0][:70]}"
                bot_git(uid, folder, [*identity, "commit", "--quiet", "--no-verify", "-m", message], cwd=code)
            head = bot_git(uid, folder, ["rev-parse", "HEAD"], cwd=code).strip()
            files = bot_git(uid, folder, ["diff", "--stat=120", f"{base_ref}...HEAD"], cwd=code).strip()
            names = bot_git(uid, folder, ["diff", "--name-only", f"{base_ref}...HEAD"], cwd=code).split()
            job.result = {
                "changed": head != head_before,
                "commit": head,
                "branch": payload.branch if payload.repo else payload.base,
                "local": not payload.repo,
                "files": names[:200],
                "stat": files[-3000:],
                "summary": "\n".join(output.strip().splitlines()[-30:])[-3000:],
                "workflows": any(name.startswith(".github/workflows/") for name in names),
            }
            job.state = "done"
            job.step = "Pronto"
    except Problem as exc:
        job.state, job.error = "error", str(exc)
    except Exception:  # noqa: BLE001 - qualquer falha vira erro legível no cartão
        logger.exception("Falha na tarefa %s", job.id)
        job.state, job.error = "error", "A máquina falhou ao executar a tarefa."
    finally:
        lock.release()


def push(key: str, payload: PushInput) -> dict[str, Any]:
    check_inputs(payload.repo, payload.branch, payload.target)
    uid = uid_for(key, create=False)
    code = workdir(key, payload.repo)
    source = mirror(key)
    if uid is None or not (code / ".git").exists() or not (source / "HEAD").exists():
        raise Problem("A máquina deste bot ainda não tem esse repositório.")
    lock = machine_locks.setdefault(key, threading.Lock())
    if not lock.acquire(blocking=False):
        raise Problem("O bot ainda está trabalhando. Espere a tarefa terminar.")
    try:
        # O upload-pack roda com o usuário do bot: o repositório dele nunca executa nada como root.
        upload = " ".join(as_bot(uid, ["git-upload-pack"]))
        run([*ROOT_GIT, "-c", "safe.directory=*", "-C", str(source), "fetch", "--quiet",
             f"--upload-pack={upload}", f"file://{code}",
             f"+refs/heads/{payload.branch}:refs/zaizai/{payload.branch}"], env=root_env(), timeout=300)
        commit = run([*ROOT_GIT, "-C", str(source), "rev-parse", f"refs/zaizai/{payload.branch}"],
                     env=root_env()).strip()
        run([*ROOT_GIT, "-C", str(source), "push", "--quiet", "origin",
             f"{commit}:refs/heads/{payload.target}"], env=root_env(payload.github_token), timeout=300)
        return {"pushed": True, "commit": commit, "target": payload.target}
    finally:
        lock.release()


def status(key: str) -> dict[str, Any]:
    uid = uid_for(key, create=False)
    folder = home(key)
    if uid is None or not folder.exists():
        return {"exists": False, "disk_mb": 0, "repos": [], "busy": False}
    repos = sorted(path.name for path in folder.iterdir() if (path / ".git").exists())
    busy = any(job.key == key and job.state in ("queued", "running") for job in jobs.values())
    return {"exists": True, "disk_mb": disk_mb(folder), "repos": repos, "busy": busy}


def discard(key: str, retire: bool) -> None:
    lock = machine_locks.setdefault(key, threading.Lock())
    if not lock.acquire(timeout=5):
        raise Problem("O bot está trabalhando. Tente de novo quando a tarefa terminar.")
    try:
        trash = WORK_DIR / ".trash"
        trash.mkdir(parents=True, exist_ok=True)
        for path in (home(key), mirror(key)):
            if path.exists():
                target = trash / f"{path.name}-{time.time_ns()}"
                path.rename(target)
                shutil.rmtree(target, ignore_errors=True)
        if retire:
            retired = WORK_DIR / ".retired"
            retired.mkdir(exist_ok=True)
            (retired / str(UUID(key))).touch()
    finally:
        lock.release()


def retired(key: str) -> bool:
    return (WORK_DIR / ".retired" / str(UUID(key))).exists()


def empty_trash() -> None:
    trash = WORK_DIR / ".trash"
    if trash.is_dir():
        for leftover in trash.iterdir():
            shutil.rmtree(leftover, ignore_errors=True)


# ---------------------------------------------------------------- API


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(WORK_DIR, 0o711)
    empty_trash()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def agent_info() -> dict[str, dict[str, Any]]:
    """Binário e versão de cada agente instalado (o build já falha se o binário não responder)."""
    info: dict[str, dict[str, Any]] = {}
    for name in AGENTS:
        binary = shutil.which(name)
        version = None
        if binary:
            try:
                out = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=5)
                version = (out.stdout or out.stderr).strip().splitlines()[0][:80] if (out.stdout or out.stderr) else None
            except (OSError, subprocess.SubprocessError):
                version = None
        info[name] = {"installed": binary is not None, "version": version, "path": binary}
    return info


@app.get("/health")
def health() -> dict[str, Any]:
    busy = sum(job.state == "running" for job in jobs.values())
    return {"status": "ok", "running": busy, "max": MAX_JOBS,
            "agents": [*AGENTS, *(["demo"] if DEMO else [])], "agent_info": agent_info()}


@app.get("/machines/{bot_id}")
def machine(bot_id: UUID, x_workstation_token: str | None = Header(None)) -> dict[str, Any]:
    require_token(x_workstation_token)
    return status(str(bot_id))


@app.post("/machines/{bot_id}/jobs", status_code=202)
def start_job(bot_id: UUID, payload: JobInput, x_workstation_token: str | None = Header(None)) -> dict:
    require_token(x_workstation_token)
    key = str(bot_id)
    if retired(key):
        raise HTTPException(410, "O bot foi excluído.")
    try:
        check_inputs(payload.repo, payload.base, payload.branch)
    except Problem as exc:
        raise HTTPException(422, str(exc)) from exc
    if any(job.key == key and job.state in ("queued", "running") for job in jobs.values()):
        raise HTTPException(409, "Este bot já está trabalhando em outra tarefa.")
    # Tarefas antigas saem da memória depois de um dia.
    for old in [job_id for job_id, job in jobs.items() if time.time() - job.started > 86400]:
        jobs.pop(old, None)
    job = Job(key, payload)
    jobs[job.id] = job
    threading.Thread(target=execute, args=(job,), daemon=True).start()
    return job.public()


@app.get("/machines/{bot_id}/jobs/{job_id}")
def job_state(bot_id: UUID, job_id: str, x_workstation_token: str | None = Header(None)) -> dict:
    require_token(x_workstation_token)
    job = jobs.get(job_id)
    if job is None or job.key != str(bot_id):
        raise HTTPException(404, "Tarefa não encontrada.")
    return job.public()


@app.post("/machines/{bot_id}/push")
def push_branch(bot_id: UUID, payload: PushInput, x_workstation_token: str | None = Header(None)) -> dict:
    require_token(x_workstation_token)
    try:
        return push(str(bot_id), payload)
    except Problem as exc:
        raise HTTPException(422, str(exc)) from exc


@app.delete("/machines/{bot_id}", status_code=204)
def delete_machine(bot_id: UUID, x_workstation_token: str | None = Header(None), retire: bool = False) -> None:
    require_token(x_workstation_token)
    try:
        discard(str(bot_id), retire)
    except Problem as exc:
        raise HTTPException(409, str(exc)) from exc
