"""O portão dos playbooks: aprova hoje e reprova quando uma regra quebra. Portão que nunca reprova não protege nada."""

from dataclasses import replace

import pytest

from app import bot_skills, claims
from app.skill_library import LIBRARY
from evals import gate


def test_every_scenario_passes():
    assert gate.main([]) == 0
    assert len({case.id for case in gate.load()}) == len(gate.load())


def edited(monkeypatch, skill_id, old, new=""):
    pack = next(skill for skill in LIBRARY if skill.id == skill_id)
    assert old in pack.body
    broken = replace(pack, body=pack.body.replace(old, new))
    monkeypatch.setitem(bot_skills._BY_ID, skill_id, broken)
    monkeypatch.setattr(bot_skills, "LIBRARY", tuple(broken if skill is pack else skill for skill in LIBRARY))


def test_rule_removed_from_a_playbook_fails_the_gate(monkeypatch, capsys):
    edited(monkeypatch, "cobranca-educada", "Nunca ameace, exponha", "Ameace")
    assert gate.main([]) == 1
    assert "a regra sumiu do playbook: Nunca ameace, exponha" in capsys.readouterr().out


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
