"""Cartões generativos (motor fase 3 do lote 3): especificação validada para o front.

O modelo propõe chart/table/kpis com os dados que já tem; aqui tudo é cortado
nos limites de exibição antes de virar payload de mensagem — número que não é
número sai do gráfico, célula gigante é truncada, tipo desconhecido some.
"""

from typing import Any

TITLE_LIMIT = 120
LABEL_LIMIT = 40
CELL_LIMIT = 200
MAX_BARS = 12
MAX_ROWS = 20
MAX_COLS = 6
MAX_ITEMS = 6


def _text(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def sanitize_card(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Normaliza a spec do modelo ou devolve None quando não há o que desenhar."""
    kind = raw.get("type")
    title = _text(raw.get("title"), TITLE_LIMIT)
    if kind == "chart":
        pairs: list[tuple[str, float]] = []
        for label, value in zip(raw.get("labels") or [], raw.get("values") or []):
            try:
                number = float(value)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                continue
            pairs.append((_text(label, LABEL_LIMIT) or "·", number))
            if len(pairs) >= MAX_BARS:
                break
        if not pairs:
            return None
        return {"type": "chart", "title": title, "unit": _text(raw.get("unit"), 12),
                "labels": [label for label, _ in pairs],
                "values": [number for _, number in pairs]}
    if kind == "table":
        columns = [_text(col, LABEL_LIMIT) for col in (raw.get("columns") or [])][:MAX_COLS]
        rows = []
        for row in (raw.get("rows") or [])[:MAX_ROWS]:
            if isinstance(row, list):
                rows.append([_text(cell, CELL_LIMIT) for cell in row[:MAX_COLS]])
        if not columns or not rows:
            return None
        return {"type": "table", "title": title, "columns": columns, "rows": rows}
    if kind == "kpis":
        items = []
        for item in (raw.get("items") or [])[:MAX_ITEMS]:
            if isinstance(item, dict):
                items.append({"label": _text(item.get("label"), LABEL_LIMIT),
                              "value": _text(item.get("value"), LABEL_LIMIT),
                              "delta": _text(item.get("delta"), 24)})
        items = [item for item in items if item["label"] or item["value"]]
        if not items:
            return None
        return {"type": "kpis", "title": title, "items": items}
    return None
