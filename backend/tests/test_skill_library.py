"""Skills de trabalho: quando chegam com a mensagem, quando o modelo abre e o que elas nunca fazem."""

import re
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app import bot_skills, chat, tool_catalog
from app.native_providers import NativeMessagesProvider
from app.providers import (
    BotProfile, Builtin, BuiltinResult, ChatCompletionsProvider, ChatContext, DraftContext, OpenSkill, Reply,
    TriageContext, WatchEvent, action_tools, available_actions, check_available, native_decision, parse_decision,
)
from app.skill_library import LIBRARY

BOT = BotProfile(name="Lia", instructions="Atenda os clientes.", focus="messages")


def context(message="Oi", **extra):
    return ChatContext(history=[], recent_checks=[], message=message, **extra)


@pytest.mark.parametrize("message, skill", [
    ("Uma cliente perguntou quanto custa a limpeza de pele", "preco-e-fechamento"),
    ("O cliente achou caro e sumiu, o que eu respondo?", "cliente-achou-caro"),
    ("Ele quer saber se tem desconto à vista", "cliente-achou-caro"),
    ("A Ana quer remarcar a consulta de quinta", "marcar-e-remarcar"),
    ("Escreve uma mensagem pra chamar de volta quem não veio no último mês", "chamar-de-volta"),
    ("Monta um orçamento de 3 portas para o João", "montar-orcamento"),
    ("Preciso cobrar o cliente que está com o boleto vencido", "cobranca-educada"),
    ("O produto chegou quebrado e ela quer o dinheiro", "reclamacao-e-troca"),
    ("Me ajuda a pedir avaliação no Google", "pedir-avaliacao"),
    ("Resume meus e-mails de hoje", "gmail"),
    ("O que tem na minha agenda amanhã?", "google-agenda"),
    ("Faz uma planilha de estoque", "planilhas"),
    ("Escreve um contrato de prestação de serviço", "documentos-e-apresentacoes"),
    ("Compara três fornecedores de embalagem", "pesquisa-ampla"),
    ("Quero definir a meta de vendas do mês", "metas-da-empresa"),
])
def test_obvious_request_brings_the_skill_along(message, skill):
    assert skill in bot_skills.guides(message)


@pytest.mark.parametrize("message", [
    "obrigado", "bom dia!", "me conte uma piada", "Qual a capital da França?", "Coloca o texto em caixa alta",
    "Cadê o meu carro?", "Como configuro o Meta Ads?", "Agora resume isso em duas linhas", "Compara o seu texto com o meu",
])
def test_ordinary_message_brings_nothing(message):
    assert bot_skills.guides(message) == {}


def test_every_skill_is_complete_and_the_screen_knows_its_name():
    screen = (Path(__file__).parents[2] / "frontend/src/catalog.ts").read_text(encoding="utf-8")
    labels, hints = screen.split("skillLabels")[1].split("}")[0], screen.split("skillHints")[1].split("}")[0]
    assert len({skill.id for skill in bot_skills.SKILLS}) == len(bot_skills.SKILLS) == 20
    for skill in bot_skills.SKILLS:
        assert f"'{skill.id}': '{skill.label}'" in labels
        assert f"'{skill.id}'" in hints
    for skill in LIBRARY:
        assert skill.cues and len(skill.body) <= 1200
        for cue in skill.cues:
            re.compile(cue)


def test_skill_already_in_the_briefing_is_not_sent_twice():
    bot = BOT.model_copy(update={"skills": ["montar-orcamento"]}).with_skills()
    assert "montar-orcamento" not in bot_skills.guides("Monta um orçamento", bot.instructions)
    assert "montar-orcamento" not in {skill.id for skill in bot_skills.openable({}, bot.instructions)}


@pytest.mark.parametrize("bot", [None, BOT])
def test_model_sees_a_short_list_and_opens_by_name(bot):
    ctx = context(bot=bot, is_primary=bot is None)
    tool = action_tools(ctx)[-1]["function"]
    assert tool["name"] == "skill_abrir"
    assert set(tool["parameters"]["properties"]["skill"]["enum"]) == {
        skill.id for skill in bot_skills.SKILLS if skill is not bot_skills.UNIVERSAL}
    assert all(skill.when in tool["description"] for skill in LIBRARY)
    assert not any(skill.body in tool["description"] for skill in LIBRARY)
    call = {"tool_calls": [{"function": {"name": "skill_abrir", "arguments": '{"skill":"gmail"}'}}]}
    assert check_available(ctx, native_decision(call, ctx)) == OpenSkill(skill="gmail")
    assert parse_decision('{"action":"open_skill","skill":"gmail"}') == OpenSkill(skill="gmail")


@pytest.mark.parametrize("skill", ["inventada", "verificacao-e-parada"])
def test_unknown_or_always_on_skill_is_refused(skill):
    with pytest.raises(ValidationError):
        OpenSkill(skill=skill)


def test_open_skill_is_not_offered_again_nor_where_it_does_not_fit():
    ctx = context(bot=BOT, skill_guides={"gmail": "..."})
    assert "gmail" not in action_tools(ctx)[-1]["function"]["parameters"]["properties"]["skill"]["enum"]
    with pytest.raises(ValueError):
        check_available(ctx, OpenSkill(skill="gmail"))
    assert "open_skill" not in available_actions(context(last_step=True))
    assert "open_skill" not in available_actions(context(subagent=True))
    assert "open_skill" in available_actions(context(delegated=True, bot=BOT))


def test_skill_never_widens_what_the_bot_can_do():
    """Com ou sem skill, as ações e as ferramentas liberadas são as mesmas."""
    everything = {skill.id: skill.body for skill in bot_skills.SKILLS}
    for extra in ({}, {"routine": True}, {"delegated": True}, {"last_step": True}):
        assert available_actions(context(bot=BOT, **extra)) == available_actions(
            context(bot=BOT, skill_guides=everything, **extra))
    assert "não dá permissão nova" in tool_catalog.NATIVE_SYSTEM
    assert "nenhuma skill dá permissão nova" in bot_skills.SYSTEM_BLOCK


CONN = SimpleNamespace(transaction=nullcontext)


class Script:
    """Provedor que segue um roteiro e guarda o que recebeu."""

    def __init__(self, *decisions):
        self.decisions, self.seen = list(decisions), []

    def decide(self, ctx):
        self.seen.append(ctx.model_copy(deep=True))
        return self.decisions.pop(0)

    def run_builtin(self, _request):
        return BuiltinResult(text="Achei três fontes.")


def run(provider, ctx, monkeypatch):
    posts = []
    monkeypatch.setattr(chat, "append_message", lambda *args, **kwargs: posts.append(args) or len(posts))
    monkeypatch.setattr(chat, "post", lambda *args, **kwargs: posts.append(args) or len(posts))
    chat.run_turn(CONN, "c", "conv", ctx, [ctx.bot], lambda: provider)
    return posts


def test_chat_opens_the_skill_and_the_same_bot_goes_on(monkeypatch):
    provider = Script(OpenSkill(skill="briefing-diario"), Builtin(tool="web_search", task="agenda da cidade"), Reply(text="Pronto."))
    posts = run(provider, context("Me ajuda a organizar isso?", bot=BOT), monkeypatch)
    first, second, third = provider.seen
    assert first.skill_guides == {}
    assert second.skill_guides == third.skill_guides == {"briefing-diario": bot_skills.known("briefing-diario").body}
    # Guia não é resultado de ferramenta: não vira dado nem dispara a revisão paga da resposta.
    assert second.tool_results == []
    assert posts[-1][-1]["turn_steps"][0] == ["Habilidade: Briefing diário", True]


def test_obvious_request_answers_in_one_call_and_shows_the_skill(monkeypatch):
    provider = Script(Reply(text="Segue o orçamento."))
    posts = run(provider, context("Monta um orçamento para o João", bot=None), monkeypatch)
    assert list(provider.seen[0].skill_guides) == ["montar-orcamento"]
    assert posts[-1][-1]["turn_steps"] == [["Habilidade: Montar orçamento", True]]


def test_task_can_open_a_skill():
    provider = Script(OpenSkill(skill="pesquisa-ampla"), Reply(text="Comparei."))
    result = chat.run_turn(CONN, "c", "conv", context("Veja isso", bot=BOT, delegated=True), [BOT],
                           lambda: provider, task_mode=True)
    assert result.status == "done" and "pesquisa-ampla" in provider.seen[1].skill_guides


def test_opening_the_same_skill_twice_does_not_loop(monkeypatch):
    provider = Script(*[OpenSkill(skill="gmail")] * 2, Reply(text="Certo."))
    run(provider, context("Veja isso", bot=BOT), monkeypatch)
    assert provider.seen[2].tool_results[-1].tool == "correcao"


@pytest.mark.parametrize("kind", [ChatCompletionsProvider, NativeMessagesProvider])
def test_drafts_carry_the_skill_of_what_the_customer_wrote(kind, monkeypatch):
    sent = []

    def complete(_self, _system, text, *_args, **_kwargs):
        sent.append(text)
        return '{"summary":"s","why":"w","draft":"d"}'

    monkeypatch.setattr(kind, "complete", complete)
    provider = object.__new__(kind)
    provider.draft_reply(DraftContext(bot=BOT, url="", title="", text="Ana: oi\nAna: nossa, tá caro"))
    provider.alert(TriageContext(bot=BOT, what="w", urgent_when="u", event=WatchEvent(
        source="gmail", body="O produto veio com defeito")))
    assert "cliente-achou-caro" in sent[0] and "reclamacao-e-troca" in sent[1]
