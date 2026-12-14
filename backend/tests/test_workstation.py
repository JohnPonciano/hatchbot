"""Máquina dev: o bot programa numa branch e só sobe para o GitHub depois do OK."""

import pytest

from tests.test_events import chat, make_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

pytestmark = needs_database


class FakeMachine:
    def __init__(self, changed=True):
        self.started = []
        self.pushed = []
        self.resets = []
        self.changed = changed

    def install(self, monkeypatch):
        from app import workstation

        monkeypatch.setattr(workstation, "configured", lambda: True)
        monkeypatch.setattr(workstation, "start", self.start)
        monkeypatch.setattr(workstation, "job", self.job)
        monkeypatch.setattr(workstation, "push", self.push)
        monkeypatch.setattr(workstation, "reset", lambda bot_id, retire=False: self.resets.append((str(bot_id), retire)))
        monkeypatch.setattr(workstation, "status", lambda bot_id: {"available": True, "exists": True,
                                                                   "disk_mb": 3, "repos": ["site"], "busy": False})

    def start(self, bot_id, body):
        self.started.append(body)
        return {"id": "job-1", "state": "queued"}

    def job(self, bot_id, job_id):
        files = ["src/Rodape.tsx", ".github/workflows/ci.yml"] if self.changed else []
        return {"id": job_id, "state": "done", "step": "Pronto", "log": ["ok"], "error": None, "result": {
            "changed": self.changed, "commit": "abc123def456", "branch": self.started[-1]["branch"],
            "files": files, "stat": "2 files changed", "summary": "Criei o rodapé.",
            "workflows": self.changed,
        }}

    def push(self, bot_id, body):
        self.pushed.append(body)
        return {"pushed": True, "commit": "abc123def456", "target": body["target"]}


@pytest.fixture
def machine(monkeypatch, tmp_path):
    from app.secret_store import initialize_key

    monkeypatch.setenv("DOT_INTEGRATIONS_KEY_FILE", str(tmp_path / "integration.key"))
    monkeypatch.setenv("WORKSTATION_DEMO", "1")
    initialize_key()
    fake = FakeMachine()
    fake.install(monkeypatch)
    return fake


def configure(browser, bot_id, **extra):
    body = {"repo": "https://github.com/loja/site.git", "base_branch": "dev", "agent": "demo",
            "github_token": "ghp_segredo123", **extra}
    return browser.post(f"/api/bots/{bot_id}/machine", json=body)


def test_bot_develops_and_asks_before_pushing(database, machine):  # noqa: F811
    from app import jobs

    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Dev")
        # Sem máquina, o bot explica em vez de prometer.
        browser.post("/api/chat", json={"content": "Implementa um rodapé no site", "bot_id": bot_id})
        assert chat(browser, bot_id)[-1]["kind"] == "text"

        saved = configure(browser, bot_id)
        assert saved.status_code == 200, saved.text
        assert saved.json()["repo"] == "loja/site" and saved.json()["has_github_token"]
        assert "ghp_segredo123" not in saved.text
        assert "ghp_segredo123" not in browser.get(f"/api/bots/{bot_id}/machine").text
        with database() as conn:
            stored = conn.execute("SELECT encrypted_github_token FROM bot_workstations").fetchone()
        assert "ghp_segredo123" not in stored["encrypted_github_token"]

        browser.post("/api/chat", json={"content": "Implementa um rodapé no site", "bot_id": bot_id})
        card = next(m for m in chat(browser, bot_id) if m["kind"] == "dev")
        assert card["payload"]["status"] == "queued"
        assert card["payload"]["branch"].startswith("zaizai/implementa-um-rodape")

        with database() as conn:
            assert jobs.process_one(conn)
        assert machine.started[0]["github_token"] == "ghp_segredo123"
        assert machine.started[0]["repo"] == "loja/site" and machine.started[0]["base"] == "dev"
        assert machine.pushed == []
        messages = chat(browser, bot_id)
        card = next(m for m in messages if m["kind"] == "dev")
        assert card["payload"]["status"] == "review"
        assert card["payload"]["result"]["files"] == ["src/Rodape.tsx", ".github/workflows/ci.yml"]
        assert "Posso subir para dev" in messages[-1]["content"]
        assert "workflows" in messages[-1]["content"]

        decided = browser.post(f"/api/approvals/{card['approval_id']}/decide",
                               json={"decision": "approve", "option": "base"})
        assert decided.json()["status"] == "approved"
        assert machine.pushed == []
        with database() as conn:
            assert jobs.process_one(conn)
        assert machine.pushed == [{"repo": "loja/site", "branch": card["payload"]["branch"],
                                   "target": "dev", "github_token": "ghp_segredo123"}]
        messages = chat(browser, bot_id)
        card = next(m for m in messages if m["kind"] == "dev")
        assert card["payload"]["status"] == "pushed" and card["payload"]["target"] == "dev"
        assert "Subi para dev" in messages[-1]["content"]


def test_branch_only_and_refusal(database, machine):  # noqa: F811
    from app import jobs

    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Dev")
        configure(browser, bot_id)
        for option in ("branch", None):
            browser.post("/api/chat", json={"content": "Corrige o bug do login", "bot_id": bot_id})
            with database() as conn:
                assert jobs.process_one(conn)
            card = [m for m in chat(browser, bot_id) if m["kind"] == "dev"][-1]
            body = {"decision": "approve", "option": option} if option else {"decision": "reject"}
            browser.post(f"/api/approvals/{card['approval_id']}/decide", json=body)
            with database() as conn:
                jobs.process_one(conn)
        assert [push["target"] for push in machine.pushed] == [machine.started[0]["branch"]]
        assert "não subi nada" in chat(browser, bot_id)[-1]["content"]


def test_machine_belongs_to_the_bot_owner(database, machine, monkeypatch):  # noqa: F811
    from app import browser

    monkeypatch.setattr(browser, "reset", lambda *_a, **_k: None)
    with client() as ana:
        login(ana)
        bot_id = make_bot(ana, "Dev")
        configure(ana, bot_id)
        with client() as bruno:
            login(bruno, "bruno@demo.local")
            assert bruno.get(f"/api/bots/{bot_id}/machine").status_code == 404
            assert configure(bruno, bot_id).status_code == 404
            assert bruno.delete(f"/api/bots/{bot_id}/machine").status_code == 404
        # Trocar o repositório sem token novo é recusado: o token era de outro repositório.
        moved = ana.post(f"/api/bots/{bot_id}/machine", json={"repo": "loja/outro", "agent": "demo"})
        assert moved.status_code == 422
        assert ana.post(f"/api/bots/{bot_id}/delete").status_code == 204
        assert (bot_id, True) in machine.resets


def test_bad_repo_and_branch_are_refused(database, machine):  # noqa: F811
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Dev")
        assert configure(browser, bot_id, repo="../etc").status_code == 422
        assert configure(browser, bot_id, base_branch="../main").status_code == 422
        assert configure(browser, bot_id, base_branch="-f").status_code == 422


def test_every_bot_gets_the_company_workspace_with_server_model(monkeypatch):
    from uuid import uuid4

    from app import workstation as ws
    from app.integrations import IntegrationOwner

    owner = IntegrationOwner(uuid4(), uuid4())
    monkeypatch.setenv("WORKSTATION_URL", "http://workstation:9100")
    monkeypatch.setenv("LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("LLM_BASE_URL", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1")
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.delenv("LLM_MODEL_CODE", raising=False)
    monkeypatch.delenv("WORKSTATION_DEFAULT_AGENT", raising=False)
    bot = uuid4()
    machine = ws.company_machine(owner, bot)
    assert machine is not None and machine.key == owner.company_id and machine.agent == "opencode"
    assert machine.label == ws.LOCAL_LABEL and machine.public(True)["default"]
    assert ws.MachineInput(repo="").agent == "opencode"
    assert ws.endpoint_for(machine) == {
        "agent_base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "agent_model": "qwen3-coder-plus"}
    # O operador troca o padrão pelo ambiente; máquina explícita continua valendo a dela.
    monkeypatch.setenv("WORKSTATION_DEFAULT_AGENT", "qwen")
    assert ws.company_machine(owner, bot).agent == "qwen"
    assert ws.MachineInput(repo="", agent="claude").agent == "claude"
    # Com chave do OpenCode no ambiente, o padrão do OpenCode é o Muse Ember Free;
    # o Qwen continua no endpoint do chat (Alibaba).
    monkeypatch.setenv("OPENCODE_API_KEY", "oc-test")
    monkeypatch.delenv("WORKSTATION_MODEL_API_KEY", raising=False)
    monkeypatch.delenv("WORKSTATION_MODEL", raising=False)
    monkeypatch.delenv("WORKSTATION_MODEL_BASE_URL", raising=False)
    assert ws.endpoint_for(ws.Machine(bot, "", "main", "opencode", None, None)) == {
        "agent_base_url": "https://opencode.ai/inference/openai/v1",
        "agent_model": "muse-ember-1.1-free"}
    assert ws.endpoint_for(ws.Machine(bot, "", "main", "qwen", None, None))["agent_model"] == "qwen3-coder-plus"
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    assert ws.company_machine(owner, bot) is None
