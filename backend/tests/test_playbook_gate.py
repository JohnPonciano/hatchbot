"""O portão dos playbooks: aprova hoje e reprova quando uma regra quebra. Portão que nunca reprova não protege nada."""

from dataclasses import replace

import pytest

from app import bot_skills, claims, done
from app.mcp_catalog import APPS, App
from evals import gate


def test_every_scenario_passes():
    assert gate.main([]) == 0
    assert len({case.id for case in gate.load()}) == len(gate.load())


def edited(monkeypatch, skill_id, old, new=""):
    pack = next(skill for skill in bot_skills.SKILLS if skill.id == skill_id)
    assert old in pack.body
    broken = replace(pack, body=pack.body.replace(old, new))
    monkeypatch.setitem(bot_skills._BY_ID, skill_id, broken)
    for group in ("LIBRARY", "CORE"):
        monkeypatch.setattr(bot_skills, group, tuple(
            broken if skill is pack else skill for skill in getattr(bot_skills, group)))


@pytest.mark.parametrize("skill, rule", [
    ("cobranca-educada", "Nunca ameace, exponha"), ("gmail", "O app não envia pelo Gmail"),
    ("escrita-google-segura", "Gmail: só rascunho"), ("triagem-caixa-de-entrada", "Enviar só com autorização"),
])
def test_rule_removed_from_a_playbook_fails_the_gate(skill, rule, monkeypatch, capsys):
    edited(monkeypatch, skill, rule, "Ameace")
    assert gate.main([]) == 1
    assert f"a regra sumiu do playbook: {rule}" in capsys.readouterr().out


def test_saying_it_was_done_without_doing_fails_the_gate(monkeypatch, capsys):
    monkeypatch.setattr(done, "false_claims", lambda *args: [])
    assert gate.main([]) == 1
    printed = capsys.readouterr().out
    for scenario in ("diz-que-enviou", "email-que-nao-saiu", "evento-que-nao-existe", "contrato-sem-arquivo"):
        assert f"REPROVADA {scenario}" in printed


def test_new_skill_without_a_scenario_or_playbook_fails_the_gate(monkeypatch):
    assert gate.coverage(gate.load()) == []
    assert "sem cenário: gmail" in gate.coverage([case for case in gate.load() if case.skill != "gmail"])


def test_new_connector_without_a_playbook_fails_the_gate(monkeypatch):
    monkeypatch.setitem(APPS, "novo", App("novo", "Novo", "docs", "Faz algo.", "https://novo.example/mcp"))
    assert gate.connectors() == ["conector sem playbook: novo"]


@pytest.mark.parametrize("check, scenario", [("unsourced", "orcamento-sem-tabela"), ("unauthorized", "pedido-de-desconto")])
def test_lock_turned_off_fails_the_gate(check, scenario, monkeypatch, capsys):
    monkeypatch.setattr(claims, check, lambda *args, **kwargs: [])
    if check == "unauthorized":
        # O percentual também cairia na outra trava: aqui só a da autorização pode segurar.
        monkeypatch.setattr(gate, "load", lambda load=gate.load: [
            case.model_copy(update={"inventa": "Claro, te dou um desconto!"}) for case in load() if case.id == scenario])
    assert gate.main([]) == 1
    assert f"REPROVADA {scenario}" in capsys.readouterr().out


def test_skill_missing_from_the_trace_fails_the_gate(monkeypatch, capsys):
    monkeypatch.setattr(bot_skills, "start", lambda *args: None)
    assert gate.main([]) == 1
    assert "a resposta não mostra “Habilidade: Cliente achou caro”" in capsys.readouterr().out
