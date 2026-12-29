"""Context room do turno (nosso motor, fase 2 — padrão do context-room do OpenBot).

Duas coisas, sem trocar o protocolo de decisões:
- resultados antigos de ferramentas são dobrados progressivamente quando o turno
  enche: os mais recentes ficam inteiros, os antigos viram uma linha — o modelo
  continua sabendo o que aconteceu sem carregar o turno inteiro a cada passo;
- o histórico de passos do turno é renderizado em texto curto para o modelo
  (e reaproveitado como registro visível na resposta final).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from .providers import ToolResult

# Orçamento dos resultados que o modelo relê a cada passo; acima dele, os antigos dobram.
RESULTS_BUDGET = 24_000
KEEP_FULL = 3
LINE_LIMIT = 180
HISTORY_LIMIT = 2_000


@dataclass
class StepRecord:
    label: str
    ok: bool = True
    detail: str = ""
    # Skill fixada no bot: aparece na resposta, mas não é um passo que o modelo precise reler.
    pinned: bool = False


def summarize_result(text: str, limit: int = LINE_LIMIT) -> str:
    """Primeira linha útil do resultado, em uma linha só."""
    for line in text.splitlines():
        stripped = " ".join(line.split())
        if stripped:
            return stripped[: limit - 1].rstrip() + "…" if len(stripped) > limit else stripped
    return ""


def fold_results(
    results: Sequence[ToolResult], *, budget: int = RESULTS_BUDGET, keep_full: int = KEEP_FULL,
) -> list[ToolResult]:
    """Dobragem progressiva: dentro do orçamento, nada muda; acima, os antigos viram resumo de uma linha."""
    total = sum(len(item.result) for item in results)
    if total <= budget:
        return list(results)
    folded: list[ToolResult] = []
    cutoff = max(0, len(results) - keep_full)
    for index, item in enumerate(results):
        if index < cutoff and len(item.result) > LINE_LIMIT:
            folded.append(item.model_copy(update={"result": summarize_result(item.result)}))
        else:
            folded.append(item)
    return folded


def render_step_history(records: Sequence[StepRecord], limit: int = HISTORY_LIMIT) -> str:
    """Passos do turno em texto curto para o modelo reler antes de decidir o próximo."""
    records = [record for record in records if not record.pinned]
    if not records:
        return ""
    lines = []
    for number, record in enumerate(records, 1):
        mark = "ok" if record.ok else "falhou"
        detail = f" — {record.detail}" if record.detail else ""
        lines.append(f"{number}. [{mark}] {record.label}{detail}")
    text = "Passos já feitos neste turno:\n" + "\n".join(lines)
    if len(text) <= limit:
        return text
    # Cabeçalho e o passo mais recente nunca saem; o miolo antigo é cortado.
    head = "Passos já feitos neste turno:\n"
    tail = lines[-1]
    return head + "…\n" + tail if len(head) + len(tail) + 2 <= limit else head + tail[: limit - len(head)]
