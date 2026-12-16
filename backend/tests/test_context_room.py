"""Context room (motor fase 2): dobragem progressiva de resultados e histórico de passos."""

from app.context_room import StepRecord, fold_results, render_step_history, summarize_result
from app.providers import ToolResult


def _result(i: int, text: str, *, error: bool = False) -> ToolResult:
    return ToolResult(server="Srv", tool=f"tool_{i}", result=text, error=error)


def test_fold_keeps_everything_within_budget():
    results = [_result(i, "curto") for i in range(5)]
    assert fold_results(results) == results


def test_fold_summarizes_old_results_and_keeps_latest_full():
    long_text = "\n".join(["primeira linha útil"] + ["detalhe " * 40] * 20)
    results = [_result(i, long_text) for i in range(6)]
    results.append(_result(6, "erro antigo", error=True))
    budget = 24_000
    assert sum(len(item.result) for item in results) > budget

    folded = fold_results(results)
    # Os 3 mais recentes ficam inteiros; os antigos viram a primeira linha.
    assert folded[-1] == results[-1] and folded[-2] == results[-2] and folded[-3] == results[-3]
    assert folded[0].result == "primeira linha útil"
    assert folded[0].tool == "tool_0" and folded[0].server == "Srv"
    assert sum(len(item.result) for item in folded) < budget


def test_summarize_result_takes_first_useful_line_capped():
    assert summarize_result("\n\n  Olá   mundo  \nresto") == "Olá mundo"
    long = summarize_result("x" * 500)
    assert len(long) == 180 and long.endswith("…")
    assert summarize_result("   \n ") == ""


def test_render_step_history_marks_outcomes_and_caps():
    records = [StepRecord("Pesquisando na internet…", True, "achei 3 fontes"),
               StepRecord("Usando ferramenta…", False, "servidor fora do ar")]
    text = render_step_history(records)
    assert "1. [ok] Pesquisando na internet… — achei 3 fontes" in text
    assert "2. [falhou] Usando ferramenta… — servidor fora do ar" in text

    many = [StepRecord(f"Passo {i}", True, "detalhe " * 30) for i in range(60)]
    capped = render_step_history(many)
    assert len(capped) <= 2_000 and "Passo 59" in capped
    assert render_step_history([]) == ""
