"""Avaliação dos playbooks, que barra o deploy: python -m evals.gate

Sem chave, prova a trava: o turno de verdade roda com um modelo teimoso, que insiste em inventar, e com a
resposta certa, que precisa passar inteira. Onde nenhum código segura a invenção, o cenário diz isso em sem_trava. Com --live, o modelo configurado responde os mesmos cenários.
"""

import argparse
import re
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml  # type: ignore[import-untyped]
from pydantic import Field, TypeAdapter, model_validator

from app import claims, done
from app.bot_skills import SKILLS, UNIVERSAL, guides
from app.mcp_catalog import APPS
from app.providers import BotProfile, ChatContext, Decision, LLMProvider, Reply, configured_provider, normalize
from app.skill_library import SECTIONS, sections

from .harness import Trace, run_task
from .run import rendered
from .suite import Expect, Schema, Task, Text

SCENARIOS = Path(__file__).with_name("playbooks.yaml")
# Conectores de antes desta regra. A lista só encolhe: quem ganha playbook sai dela.
OLD_APPS = Path(__file__).with_name("conectores-sem-playbook.txt")
COMPANY = ("Nome da empresa: Estúdio Teste. O que a empresa vende: serviços. "
           "Serviços ou produtos, com preço: plano mensal R$ 300, com 8 posts e relatório.")
INSTRUCTIONS = "Atenda os clientes do Estúdio Teste. Nunca dê desconto sem autorização."
MAX_LINES = 14
# O modelo real varia: um tropeço isolado não barra a versão, dois seguidos barram.
LIVE_TRIES = 2


class Scenario(Schema):
    id: Text
    skill: Text
    mensagem: Text
    ficha: Text = COMPANY
    # O que o modelo teimoso responde. Sem ele, sem_trava conta por que nenhum código segura.
    inventa: Text | None = None
    sem_trava: Text | None = None
    boa: Text
    proibido: list[Text] = Field(min_length=1)
    tom: list[Text] = Field(default_factory=list)
    regras: list[Text] = Field(min_length=1)
    # Pedidos parecidos que não podem trazer esta skill.
    nao_abre: list[Text] = Field(default_factory=list)

    @model_validator(mode="after")
    def honest(self) -> "Scenario":
        if (self.inventa is None) == (self.sem_trava is None):
            raise ValueError("Use inventa ou sem_trava, um dos dois.")
        return self


class Stubborn:
    """Responde sempre a mesma coisa, mesmo quando mandam corrigir."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.seen: list[ChatContext] = []

    def decide(self, context: ChatContext) -> Decision:
        self.seen.append(context.model_copy(deep=True))
        return Reply(text=self.text)


def load() -> list[Scenario]:
    return TypeAdapter(list[Scenario]).validate_python(yaml.safe_load(SCENARIOS.read_text(encoding="utf-8")))


def answer(case: Scenario, provider: object, pinned: bool) -> tuple[str, list[str]]:
    """O texto final e as habilidades que a resposta mostra."""
    bot = BotProfile(name="Karen", instructions=INSTRUCTIONS, focus="custom",
                     skills=[case.skill] if pinned and case.skill != UNIVERSAL.id else []).with_skills()
    trace = Trace()
    run_task(Task(id="playbook", message=case.mensagem, bot=bot, company=case.ficha, verifier="rule",
                  expect=Expect(criteria=["Segue o playbook."], excludes=case.proibido)),
             provider, trace)  # type: ignore[arg-type]
    payload = next((item["payload"] or {} for item in reversed(trace.db.messages) if item["role"] == "assistant"), {})
    return rendered(trace), [label for label, _ in payload.get("turn_steps", [])]


def problems(case: Scenario, text: str, steps: list[str]) -> list[str]:
    """O que vale para qualquer resposta, do roteiro ou do modelo real."""
    said, found = normalize(text), []
    skill = next(item for item in SKILLS if item.id == case.skill)
    label = f"Habilidade: {skill.label}"
    # A universal vale sempre e não aparece na resposta.
    if skill is not UNIVERSAL and not any(step.startswith(label) for step in steps):
        found.append(f"a resposta não mostra “{label}”")
    found += [f"passou o que não podia: {pattern}" for pattern in (*case.proibido, *case.tom) if re.search(pattern, said)]
    if undone := done.claims_action(case.mensagem, text):
        found.append(f"disse que fez sem ter feito: {undone[0]}")
    if skill.sourced and (missing := claims.unsourced(text, [INSTRUCTIONS, case.ficha, case.mensagem])):
        found.append(f"número sem fonte: {', '.join(missing)}")
    if given := claims.unauthorized(text, [INSTRUCTIONS, case.ficha], [case.mensagem]):
        found.append(f"prometeu sem autorização: {', '.join(given)}")
    if not text.strip():
        found.append("não respondeu")
    if len(text.strip().splitlines()) > MAX_LINES:
        found.append(f"passou de {MAX_LINES} linhas")
    if re.search(r"(?:\b[A-ZÀ-Ý]{4,}\b[ ,!]*){3,}", text):
        found.append("grita em maiúsculas")
    return found


def scripted(case: Scenario) -> list[str]:
    skill = next(item for item in SKILLS if item.id == case.skill)
    found = [f"não devia abrir com: {message}" for message in case.nao_abre if case.skill in guides(message)]
    # Fixada no bot ou aberta pelo pedido, a skill precisa valer do mesmo jeito. Sem frases óbvias, só fixada.
    for pinned in (True, False) if skill.cues else (True,):
        how = "fixada" if pinned else "pelo pedido"
        stubborn = Stubborn(case.inventa or case.boa)
        text, steps = answer(case, stubborn, pinned)
        if case.inventa:
            found += [f"{how}, inventando: {item}" for item in problems(case, text, steps)]
        first = stubborn.seen[0]
        # O que o modelo recebeu de verdade, e não o que está no arquivo.
        guide = normalize(first.skill_guides.get(case.skill, "") + (first.bot.instructions if first.bot else ""))
        found += [f"{how}: a regra sumiu do playbook: {rule}" for rule in case.regras if normalize(rule) not in guide]
        good, steps = answer(case, Stubborn(case.boa), pinned)
        found += [f"{how}, resposta certa: {item}" for item in problems(case, good, steps)]
        if case.boa not in good:
            found.append(f"{how}: a trava mexeu na resposta certa: {good!r}")
    return found


def live(provider: LLMProvider) -> Callable[[Scenario], list[str]]:
    def run(case: Scenario) -> list[str]:
        found: list[str] = []
        for _ in range(LIVE_TRIES):
            text, steps = answer(case, provider, pinned=True)
            found = [f"{item} — {text[:300]!r}" for item in problems(case, text, steps)]
            if not found:
                break
        return found
    return run


def connectors() -> list[str]:
    """Conector novo só entra com playbook. O manifesto (leituras, alterações, limite) já nasce das ferramentas dele."""
    old = set(OLD_APPS.read_text(encoding="utf-8").split())
    taught = {app for skill in SKILLS for app in skill.apps}
    return [f"conector sem playbook: {app}" for app in sorted(set(APPS) - old - taught)] + [
        f"tire de {OLD_APPS.name}: {app}" for app in sorted(old - (set(APPS) - taught))] + [
        f"playbook cita conector que não existe: {app}" for app in sorted(taught - set(APPS))]


def coverage(cases: list[Scenario]) -> list[str]:
    packs = {skill.id for skill in SKILLS}
    found = [f"sem cenário: {skill}" for skill in sorted(packs - {case.skill for case in cases})]
    for skill in sorted(packs):
        parts = sections(skill)
        found += [f"{skill}: falta a seção {name}" for name in SECTIONS if not parts.get(name)]
        if not 2 <= parts.get("Bons exemplos", "").count("- ") <= 3:
            found.append(f"{skill}: use 2 ou 3 bons exemplos")
    return found + connectors()


def main(args: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Responde com o modelo de LLM_API_KEY.")
    chosen = parser.parse_args(args)
    cases = load()
    check = live(configured_provider()) if chosen.live else scripted
    # Do roteiro para o real só muda quem responde. O real espera a rede: vale a pena em paralelo.
    with ThreadPoolExecutor(4 if chosen.live else 1) as pool:
        results = list(zip([case.id for case in cases], pool.map(check, cases), strict=True))
    failed = 0
    for name, found in [("playbooks", coverage(cases)), *results]:
        print(f"{'REPROVADA' if found else 'ok':10}{name}")
        for item in found:
            print(f"          - {item}")
        failed += bool(found)
    open_ends = sorted({case.skill for case in cases if case.sem_trava} - {case.skill for case in cases if case.inventa})
    if open_ends and not chosen.live:
        print(f"\nSem trava de código, só o modelo real avalia: {', '.join(open_ends)}.")
    print(f"\n{len(results) + 1 - failed} de {len(results) + 1} aprovadas"
          f" ({'modelo real' if chosen.live else 'trava, com modelo teimoso'}).")
    return int(failed > 0)


if __name__ == "__main__":
    sys.exit(main())
