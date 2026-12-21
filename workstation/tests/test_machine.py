"""Máquina dev: cada bot no próprio usuário, token só no espelho, push só quando pedido."""

import importlib
import os
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
pytestmark = pytest.mark.skipif(os.geteuid() != 0, reason="precisa de root para trocar de usuário")


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def service(tmp_path, monkeypatch):
    remotes = tmp_path / "github"
    origin = remotes / "loja" / "site.git"
    origin.parent.mkdir(parents=True)
    git("init", "--bare", "--quiet", "-b", "main", str(origin))
    seed = tmp_path / "seed"
    git("clone", "--quiet", str(origin), str(seed))
    (seed / "README.md").write_text("# Site\n")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "--quiet", "--allow-empty", "-m", "zero", cwd=seed)
    git("add", ".", cwd=seed)
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "--quiet", "-m", "inicio", cwd=seed)
    git("push", "--quiet", "origin", "main", cwd=seed)
    git("push", "--quiet", "origin", "main:dev", cwd=seed)
    work = tmp_path / "work"
    monkeypatch.setenv("WORK_DIR", str(work))
    monkeypatch.setenv("WORKSTATION_DEMO", "1")
    monkeypatch.setenv("WORKSTATION_GIT_BASE", f"file://{remotes}")
    monkeypatch.setenv("WORKSTATION_TOKEN", "t")
    sys.modules.pop("service", None)
    module = importlib.import_module("service")
    module.origin = origin
    # O usuário do bot precisa atravessar as pastas até /work, como no contêiner.
    for folder in [tmp_path, *tmp_path.parents]:
        if folder == Path("/tmp") or folder == Path("/"):
            break
        os.chmod(folder, folder.stat().st_mode | 0o011)
    return module


def finish(service, job):
    service.execute(job)
    assert job.state == "done", (job.error, list(job.log))
    return job.result


def test_job_works_on_a_branch_and_push_needs_a_call(service):
    bot = str(uuid4())
    job = service.Job(bot, service.JobInput(repo="loja/site", base="dev", branch="zaizai/rodape",
                                            goal="Adicionar rodapé", agent="demo", author="Dev"))
    result = finish(service, job)
    assert result["changed"] and result["files"] == ["ZAIZAI.md"]
    # Nada subiu ainda.
    assert "zaizai/rodape" not in git("--git-dir", str(service.origin), "branch")
    folder = service.home(bot)
    uid = service.uid_for(bot, create=False)
    assert folder.stat().st_uid == uid and oct(folder.stat().st_mode)[-3:] == "700"
    assert (folder / "site" / "ZAIZAI.md").stat().st_uid == uid
    pushed = service.push(bot, service.PushInput(repo="loja/site", branch="zaizai/rodape", target="dev"))
    assert pushed["pushed"]
    assert "Adicionar rodapé" in git("--git-dir", str(service.origin), "show", "dev:ZAIZAI.md")
    assert "ZAIZAI.md" not in git("--git-dir", str(service.origin), "ls-tree", "--name-only", "main")


def test_bots_do_not_see_each_other(service):
    one, two = str(uuid4()), str(uuid4())
    for bot in (one, two):
        finish(service, service.Job(bot, service.JobInput(
            repo="loja/site", base="main", branch="zaizai/x", goal="Oi", agent="demo")))
    other_uid = service.uid_for(two, create=False)
    probe = subprocess.run(
        service.as_bot(other_uid, ["ls", str(service.home(one))]), capture_output=True, text=True,
        env=service.sandbox_env(service.home(two)),
    )
    assert probe.returncode != 0
    write = subprocess.run(
        service.as_bot(other_uid, ["touch", str(service.mirror(one) / "HEAD")]), capture_output=True,
        env=service.sandbox_env(service.home(two)),
    )
    assert write.returncode != 0


def test_hook_in_bot_repo_never_runs_as_root(service, tmp_path):
    bot = str(uuid4())
    finish(service, service.Job(bot, service.JobInput(
        repo="loja/site", base="main", branch="zaizai/y", goal="Oi", agent="demo")))
    code = service.home(bot) / "site"
    marker = tmp_path / "pwned"
    hooks = code / ".git" / "hooks"
    for name in ("pre-push", "post-checkout", "reference-transaction", "pre-commit"):
        (hooks / name).write_text(f"#!/bin/sh\nid -u > {marker}\n")
        os.chmod(hooks / name, 0o755)
    with (code / ".git" / "config").open("a") as config:
        config.write(f"[core]\n\tfsmonitor = id -u > {marker}\n[uploadpack]\n\tpackObjectsHook = id -u > {marker}\n")
    service.push(bot, service.PushInput(repo="loja/site", branch="zaizai/y", target="zaizai/y"))
    assert not marker.exists() or marker.read_text().strip() != "0"


def test_opencode_settings_have_no_secret_and_deny_push(service, tmp_path):
    import json as jsonlib

    folder = tmp_path / "bot-home"
    folder.mkdir()
    service.opencode_settings(
        folder, 0, "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions",
        "qwen3-coder-plus")
    path = folder / ".config" / "opencode" / "opencode.json"
    config = jsonlib.loads(path.read_text())
    assert config["model"] == "zaizai/qwen3-coder-plus"
    provider = config["providers"]["zaizai"]
    assert provider["settings"]["baseURL"] == "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
    assert provider["env"] == ["ZAIZAI_API_KEY"]
    assert "sk-" not in path.read_text()
    permissions = {(p["action"], p["resource"]): p["effect"] for p in config["permissions"]}
    assert permissions[("shell", "git push *")] == "deny"
    assert permissions[("read", "*.env")] == "deny"
    assert oct(path.stat().st_mode)[-3:] == "600"
    # Symlink plantado pelo agente é removido, não seguido, mesmo escrevendo como root.
    victim = tmp_path / "victim.txt"
    victim.write_text("keep")
    path.unlink()
    path.symlink_to(victim)
    service.opencode_settings(folder, 0, "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
                              "qwen3-coder-plus")
    assert victim.read_text() == "keep"
    assert not path.is_symlink()
    with pytest.raises(service.Problem):
        service.opencode_settings(folder, 0, "", "qwen3-coder-plus")


def test_inputs_are_checked(service):
    for repo, branch in (("../x", "a"), ("a/b/c", "a"), ("a/b", "../main"), ("a/b", "-f"), ("a/b", "x.lock")):
        with pytest.raises(service.Problem):
            service.check_inputs(repo, branch)
    bot = str(uuid4())
    service.discard(bot, retire=True)
    assert service.retired(bot)


def test_demo_agent_is_refused_outside_demo(service, monkeypatch):
    monkeypatch.setattr(service, "DEMO", False)
    job = service.Job(str(uuid4()), service.JobInput(repo="loja/site", base="main", branch="zaizai/z",
                                                     goal="Oi", agent="demo"))
    service.execute(job)
    assert job.state == "error" and "demonstração" in job.error
    time.sleep(0)


def test_company_workspace_needs_no_github(service):
    """Pasta de trabalho padrão: git local, guarda o histórico e não tem o que subir."""
    company = str(uuid4())
    first = finish(service, service.Job(company, service.JobInput(
        repo="", base="main", branch="main", goal="Criar uma página de contato", agent="demo")))
    assert first["changed"] and first["files"] == ["ZAIZAI.md"] and first["local"]
    second = finish(service, service.Job(company, service.JobInput(
        repo="", base="main", branch="main", goal="Ajustar o título", agent="demo")))
    assert second["files"] == ["ZAIZAI.md"]
    text = (service.home(company) / "workspace" / "ZAIZAI.md").read_text()
    assert "Criar uma página de contato" in text and "Ajustar o título" in text
    with pytest.raises(service.Problem):
        service.push(company, service.PushInput(repo="", branch="main", target="main"))


def test_failed_agent_command_raises_instead_of_succeeding(service):
    # EXEC-1: comando do agente com exit != 0 era marcado done/Pronto sem erro.
    env = dict(os.environ)
    with pytest.raises(service.Problem):
        service.run([sys.executable, "-c", "import sys; print('falhou'); sys.exit(7)"], env=env)
    assert service.run([sys.executable, "-c", "print('ok')"], env=env) == "ok"
