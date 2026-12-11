import json
from io import BytesIO

import pytest
from openpyxl import Workbook

from app import python_sandbox
from app.providers import ChatCompletionsProvider
from tests.test_agent import upload
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

requires_runtime = pytest.mark.skipif(
    python_sandbox.runtime() is None, reason="Configure PYTHON_SANDBOX_RUNTIME."
)


def test_artifacts_reject_paths_and_unapproved_formats():
    for name in ("../dados.csv", "codigo.py", "pagina.html"):
        with pytest.raises(python_sandbox.SandboxError, match="formato inválido"):
            python_sandbox.collect(python_sandbox.ARTIFACT_MARKER + json.dumps([name, "MTY="]).encode())


@requires_runtime
def test_runtime_can_read_attachments_but_has_no_host_files_or_secrets(monkeypatch):
    monkeypatch.setenv("SANDBOX_TEST_SECRET", "nao-deve-aparecer")
    code = """
import os
assert 'SANDBOX_TEST_SECRET' not in os.environ
for path, mode in [('/etc/passwd', 'r'), ('/input/dados.csv', 'w'), ('/inexistente', 'w')]:
    try:
        open(path, mode)
    except OSError:
        pass
    else:
        raise AssertionError("O sandbox deixou passar " + path)
with open('/input/dados.csv') as f:
    print(f.read().strip())
entregar_arquivo('total.csv', 'total\\n16')
"""
    output, artifacts = python_sandbox.execute(code, {"dados.csv": b"valor\n16"})
    assert output == "valor\n16"
    assert artifacts == [python_sandbox.SandboxFile("total.csv", b"total\n16")]


@requires_runtime
def test_runtime_stops_an_unbounded_program():
    with pytest.raises(python_sandbox.SandboxError, match="limite"):
        python_sandbox.execute("while True:\n    pass", {})


@requires_runtime
@pytest.mark.skipif(not python_sandbox.available_packages(), reason="Instale os pacotes WASI.")
def test_runtime_reads_an_excel_workbook():
    workbook = Workbook()
    workbook.active.append(["Resumo", 16])
    content = BytesIO()
    workbook.save(content)
    code = """
from openpyxl import load_workbook
workbook = load_workbook('/input/resumo.xlsx', read_only=True)
print(workbook.active['B1'].value)
"""
    output, _ = python_sandbox.execute(code, {"resumo.xlsx": content.getvalue()})
    assert output == "16"


@needs_database
@requires_runtime
@pytest.mark.usefixtures("database")
def test_chat_executes_python_and_delivers_artifact_to_owner(monkeypatch):
    class Model(ChatCompletionsProvider):
        def complete(self, system, text, images=None, kind="decide", **kwargs):
            data = json.loads(text)
            if kind == "sandbox_code":
                assert "dados.csv" in data["files"]
                assert "valor" not in data
                return json.dumps({"code": (
                    "import csv\n"
                    "with open('/input/dados.csv') as f:\n"
                    "    total = sum(int(row['valor']) for row in csv.DictReader(f))\n"
                    "print(total)\n"
                    "entregar_arquivo('total.csv', 'total\\n' + str(total))"
                )})
            assert data["sandbox_python"] is True
            assert "code_interpreter" in data["builtin_tools"]
            if data.get("tool_results"):
                assert "total.csv" in data["tool_results"][0]["result"]
                return '{"action":"reply","text":"Somei os valores. O total é 16."}'
            return '{"action":"builtin_tool","tool":"code_interpreter","task":"Some o CSV e gere total.csv."}'

    monkeypatch.setattr(
        "app.integrations.configured_provider", lambda _tier: Model("https://example.test/v1", "m", "")
    )
    ana = login(client())
    file = upload(ana, b"valor\n7\n9\n", "dados.csv", "text/csv").json()
    sent = ana.post("/api/chat", json={
        "content": "Some a planilha e gere total.csv.", "attachment_ids": [file["id"]],
    })
    assert sent.status_code == 204, sent.text
    messages = ana.get("/api/chat").json()
    artifact = next(
        item for message in messages if message["role"] == "assistant"
        for item in (message["payload"] or {}).get("attachments", [])
    )
    assert artifact["name"] == "total.csv"
    path = f"/api/attachments/{artifact['id']}"
    assert ana.get(path).content == b"total\n16"
    assert login(client(), "bruno@demo.local").get(path).status_code == 404
    follow_up = ana.post("/api/chat", json={"content": "Repita a soma com a planilha anterior."})
    assert follow_up.status_code == 204, follow_up.text
    history = ana.get("/api/chat").json()
    assert sum(
        item["name"] == "total.csv"
        for message in history for item in (message["payload"] or {}).get("attachments", [])
    ) == 2
