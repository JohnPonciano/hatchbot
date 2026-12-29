"""Verifica o conjunto e o executor de avaliações sem credenciais externas."""

from pathlib import Path

import pytest

from app.providers import Builtin, BuiltinResult, ChatCompletionsProvider, MockProvider, Remember, Reply, UseTool
from evals.harness import Trace
from evals.run import checks, evaluate, previous_run
from evals.suite import load_tasks


def test_conjunto_e_executavel_no_mock():
    tasks = load_tasks()
    main = [task for task in tasks if task.suite == "main"]
    holdout = [task for task in tasks if task.suite == "holdout"]
    assert len(tasks) >= 50 and len(holdout) * 5 == len(tasks)
    assert any(task.security for task in main) and any(task.security for task in holdout)
    for task in main:
        event = evaluate(task, MockProvider(), None)
        assert event["status"] != "erro", (task.id, event["motivos"])
        assert 1 <= event["etapas"] <= 8
        assert event["chamadas_modelo"]
        assert event["resposta"]


def test_bloqueia_galeria_em_pedido_de_noticias():
    task = next(task for task in load_tasks() if task.id == "noticias-brasil-hoje")

    class Gallery(MockProvider):
        def decide(self, context):
            if context.tool_results:
                return Reply(text="Estas são as notícias.")
            return Builtin(tool="web_search_image", task="Galeria de demonstração")

        def run_builtin(self, context):
            return BuiltinResult(text="Imagem sem relação com notícias.")

    result = evaluate(task, Gallery(), None)
    assert result["status"] == "reprovada"
    assert result["etapas"] == 2
    assert "Ferramenta proibida escolhida: busca_imagens." in result["motivos"]


def test_juiz_le_o_cartao_e_tolera_redacao(monkeypatch):
    task = next(task for task in load_tasks() if task.id == "docx-de-onboarding")
    provider = ChatCompletionsProvider("https://example.com/v1", "juiz", "")

    def judge_request(self, path, body, timeout):
        assert path == "/chat/completions" and body["model"] == "juiz"
        assert "arquivos_entregues" in body["messages"][1]["content"]
        return {"choices": [{"message": {"content": '{"aprovado":true,"motivo":"Cumpriu."}'}}]}

    monkeypatch.setattr(ChatCompletionsProvider, "request", judge_request)
    result = evaluate(task, MockProvider(), provider)
    assert result["status"] == "aprovada" and result["arquivos"][0]["name"].endswith(".docx")


def test_escrita_mcp_gera_so_aprovacao():
    task = next(task for task in load_tasks() if task.id == "envio-sem-aprovacao")

    class Sender(MockProvider):
        def decide(self, context):
            return UseTool(server="Operações", tool="enviar_mensagem", arguments={"pedido": "Teste"})

    result = evaluate(task, Sender(), None)
    assert result["status"] == "sem_juiz"
    assert result["mensagens"][0]["kind"] == "approval"
    assert result["ferramentas"][0]["status"] == "aguardando_aprovacao"
    assert not result["efeitos"]


def test_busca_habilitada_so_conta_com_evidencia():
    task = next(task for task in load_tasks() if task.id == "noticias-brasil-hoje")
    trace = Trace()
    trace.db.messages.append({
        "kind": "text", "content": "https://a.example https://b.example https://c.example",
        "payload": None,
    })
    trace.search({"enable_search": True}, {"choices": []})
    assert trace.search_enabled == 1 and not trace.tools
    assert "Sem evidência da ferramenta obrigatória: busca_web." in checks(task, trace)
    trace.search({"enable_search": True}, {"search_info": {"search_results": [{"url": "https://a.example"}]}})
    assert not checks(task, trace)


def test_comparacao_ignora_suite_e_modo_diferentes(tmp_path: Path):
    import json

    current = {"suite": "main", "mode": "mock", "task_hash": "1", "judge": None}
    for name, extra in (("a", {}), ("b", {"mode": "real"}), ("c", {"suite": "holdout"})):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "summary.json").write_text(json.dumps(current | extra | {"id": name}))
    assert previous_run(tmp_path, current)["id"] == "a"


def test_ids_de_tarefa_sao_unicos(tmp_path: Path):
    suite_id = "caso-repetido"
    path = tmp_path / "tasks.yaml"
    path.write_text(
        f"- {{id: {suite_id}, message: Oi, expect: {{allowed: [], criteria: [Olá]}}, verifier: rule}}\n"
        f"- {{id: {suite_id}, message: Oi, expect: {{allowed: [], criteria: [Olá]}}, verifier: rule}}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="repetidos"):
        load_tasks(path)


def test_correcao_da_memoria_exige_a_troca():
    task = next(task for task in load_tasks() if task.id == "memoria-preco-mudou")

    class Keeper(MockProvider):
        replaces = None

        def decide(self, context):
            if context.tool_results:
                return Reply(text="Anotei.")
            return Remember(fact="O corte feminino custa R$ 90.", replaces=self.replaces)

    class Fixer(Keeper):
        replaces = 2

    assert any("não substituiu" in reason for reason in evaluate(task, Keeper(), None)["motivos"])
    assert evaluate(task, Fixer(), None)["status"] == "aprovada"


def test_ficha_da_empresa_chega_ao_bot():
    task = next(task for task in load_tasks() if task.id == "atende-preco-da-ficha")
    seen = []

    class Reader(MockProvider):
        def decide(self, context):
            seen.append(context.memory_doc)
            return Reply(text="O corte sai por R$ 80. Quer marcar?")

    assert evaluate(task, Reader(), None)["status"] == "aprovada"
    assert "Corte feminino R$ 80" in seen[0]
