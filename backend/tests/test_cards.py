"""Cartões generativos: spec validada no servidor e decisão show_card no parser."""

from app.cards import sanitize_card
from app.providers import ShowCard, parse_decision


def test_chart_sanitizes_pairs_and_drops_bad_values():
    spec = sanitize_card({
        "type": "chart", "title": " Vendas  da semana ", "unit": "R$",
        "labels": ["Seg", "Ter", "Qua", "Qui"],
        "values": [1200, "800", "ops", 1500],
    })
    assert spec == {"type": "chart", "title": "Vendas da semana", "unit": "R$",
                    "labels": ["Seg", "Ter", "Qui"], "values": [1200.0, 800.0, 1500.0]}


def test_table_and_kpis_are_capped():
    spec = sanitize_card({
        "type": "table", "title": "Gastos",
        "columns": ["Item", "Valor", "Extra1", "Extra2", "Extra3", "Extra4", "Extra5"],
        "rows": [["Mercado", "R$ 200"] for _ in range(30)],
    })
    assert spec is not None
    assert len(spec["columns"]) == 6
    assert len(spec["rows"]) == 20

    kpis = sanitize_card({"type": "kpis", "title": "Dia", "items": [
        {"label": "E-mails", "value": "12", "delta": "+3"},
        {"label": "", "value": ""},
    ]})
    assert kpis == {"type": "kpis", "title": "Dia",
                    "items": [{"label": "E-mails", "value": "12", "delta": "+3"}]}


def test_invalid_specs_return_none():
    assert sanitize_card({"type": "chart", "labels": [], "values": []}) is None
    assert sanitize_card({"type": "table", "columns": [], "rows": []}) is None
    assert sanitize_card({"type": "pizza", "title": "x"}) is None


def test_parse_decision_accepts_show_card():
    decision = parse_decision(
        '{"action":"show_card","card":{"type":"chart","title":"Vendas",'
        '"labels":["Seg"],"values":[10]}}')
    assert isinstance(decision, ShowCard)
    assert decision.card.type == "chart"
