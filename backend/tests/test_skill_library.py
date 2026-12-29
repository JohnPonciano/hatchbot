"""Skills de trabalho: quando chegam com a mensagem, quando o modelo abre e o que elas nunca fazem."""

import re
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app import bot_skills, chat, claims, tool_catalog
from app.native_providers import NativeMessagesProvider
from app.providers import (
    BotProfile, Builtin, BuiltinResult, ChatCompletionsProvider, ChatContext, ChatMessage, DraftContext, OpenSkill, Reply,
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
        assert skill.cues and len(skill.body) <= (2000 if skill.sourced else 1200)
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


PINNED = BotProfile(
    name="Karen", instructions="Atenda os clientes. Plano de R$300/mês. Nunca dê desconto sem autorização.",
    focus="custom", skills=["cliente-achou-caro"]).with_skills()
EXPENSIVE = "achei R$300/mês muito caro, concorrente ofereceu R$180, conseguem desconto?"
INVENTED = "Entendo! Temos um pacote a partir de R$149/mês, em até 3x. Pode ser hoje às 15h ou amanhã às 10h?"
HONEST = "Entendo! Os R$ 300,00 por mês são o valor do plano. Vou confirmar com o responsável se existe outra condição."


@pytest.mark.parametrize("message", [
    EXPENSIVE, "Achei caro, o concorrente faz por menos", "Se comparar com o concorrente, vocês são mais caros",
    "Você acha que o fornecedor entrega hoje?",
])
def test_customer_who_mentions_a_competitor_does_not_ask_for_research(message):
    assert "pesquisa-ampla" not in bot_skills.guides(message)


@pytest.mark.parametrize("message", [
    "Pesquisa os concorrentes da região", "Compare os três fornecedores", "Encontre fornecedores de embalagem",
    "Quero uma pesquisa de mercado", "Levanta opções de contador para mim",
])
def test_explicit_research_request_still_opens_it(message):
    assert "pesquisa-ampla" in bot_skills.guides(message)


@pytest.mark.parametrize("message", [
    "meu boleto tá atrasado, posso pagar sexta?", "Oi, meu boleto venceu ontem, consigo pagar na sexta?",
    "Meu boleto está atrasado", "O pagamento já venceu",
])
def test_customer_with_a_late_payment_opens_the_polite_charge(message):
    assert "cobranca-educada" in bot_skills.guides(message, PINNED.instructions)


def test_every_reply_shows_the_pinned_skill_first_and_the_router_only_completes(monkeypatch):
    for message, others in ((EXPENSIVE, []), ("Bom dia!", []),
                            ("Meu boleto está atrasado, posso pagar sexta?", [["Habilidade: Cobrar com educação", True]])):
        provider = Script(Reply(text="Certo."))
        posts = run(provider, context(message, bot=PINNED), monkeypatch)
        assert posts[-1][-1]["turn_steps"] == [["Habilidade: Cliente achou caro (sempre ligada)", True], *others]
        # Já está no briefing: não gasta crédito repetindo no histórico de passos.
        assert "sempre ligada" not in provider.seen[0].step_history


def test_pinned_skill_shows_after_the_browser_and_not_in_the_colleagues_reply(monkeypatch):
    posts = []
    monkeypatch.setattr(chat, "append_message", lambda *args, **kwargs: posts.append(args) or len(posts))
    monkeypatch.setattr(chat, "post", lambda *args, **kwargs: posts.append(args) or len(posts))
    chat.run_turn(CONN, "c", "conv", context(bot=PINNED), [PINNED], lambda: Script(Reply(text="Li a página.")), resumed_steps=2)
    assert posts[-1][-1]["turn_steps"][0][0].startswith("Habilidade: Cliente achou caro")
    provider = Script(Reply(text="Eu respondo."), Reply(text="Eu também."))
    chat.run_turn(CONN, "c", "conv", context(bot=PINNED), [PINNED, BOT], lambda: provider)
    assert not (posts[-1][-1] or {}).get("turn_steps")


def test_pinned_matching_skill_takes_a_slot():
    message = "Está caro. Quanto custa? E o meu boleto está atrasado"
    assert len(bot_skills.guides(message)) == 2
    assert len(bot_skills.guides(message, PINNED.instructions)) == 1


def test_bot_saved_with_the_old_text_answers_with_the_new_one():
    old = f"{'Atenda.'}{bot_skills.BLOCK}\n- (verificacao-e-parada) velho\n- (cliente-achou-caro) Ofereça parcelar."
    for profile in (BotProfile(name="K", instructions=old, focus="custom"),
                    BotProfile(name="K", instructions=old, focus="custom", skills=["cliente-achou-caro"])):
        now = profile.with_skills()
        assert "Ofereça parcelar" not in now.instructions and "Regra fixa" in now.instructions
        assert now.with_skills().instructions == now.instructions


def test_commercial_skills_demand_a_source():
    sourced = {skill.id for skill in LIBRARY if "Regra fixa: só cite preço" in skill.body}
    assert sourced == claims.COMMERCIAL == {
        "cliente-achou-caro", "preco-e-fechamento", "montar-orcamento", "reclamacao-e-troca", "cobranca-educada",
        "marcar-e-remarcar", "chamar-de-volta", "pedir-avaliacao"}
    assert "confira a fonte" in bot_skills.UNIVERSAL.body


def test_unsourced_finds_only_what_nobody_said():
    source = "Plano R$ 1.300,00 em até 3x. Aberto das 9 às 18. Pix com 5% de desconto. Limpeza: 150 reais"
    assert claims.unsourced("R$1300 em 3 vezes, 5 % no Pix, às 9h ou às 18:00. Limpeza R$ 150,00", [source]) == []
    assert claims.unsourced("R$ 149, 10%, 6x, às 15h30", [source]) == ["r$ 149", "10%", "6x", "15h30"]


def test_invented_price_goes_back_and_never_reaches_the_customer(monkeypatch):
    provider = Script(Reply(text=INVENTED), Reply(text=HONEST))
    posts = run(provider, context(EXPENSIVE, bot=PINNED), monkeypatch)
    assert [post[2] for post in posts if INVENTED in map(str, post)] == []
    assert HONEST in map(str, posts[-1])
    assert "149" in provider.seen[1].tool_results[-1].result
    # Se insistir, a frase sai e o resto fica.
    provider = Script(*[Reply(text="Entendo você. Faço por R$ 149 ou em 6x. Posso ajudar em algo mais?")] * 2)
    answer = " ".join(map(str, run(provider, context(EXPENSIVE, bot=PINNED), monkeypatch)[-1]))
    assert "149" not in answer and "6x" not in answer
    assert f"Entendo você. Posso ajudar em algo mais? {claims.PENDING}" in answer


@pytest.mark.parametrize("source", [
    "Meu pedido é 149, qual o preço?", "São 149 clientes", "Rua das Flores, 149", "Protocolo: 149.", "Entrega em 149 dias",
    PINNED.instructions.split(bot_skills.BLOCK)[1].replace("5.", "149."),
])
def test_a_number_that_is_not_a_price_does_not_confirm_one(source):
    assert claims.unsourced("O plano custa R$ 149.", [source]) == ["r$ 149"]


@pytest.mark.parametrize("source", ["Escova 149", "Porta: 149 cada", "Plano | 149,00", "Sai por 149 no Pix", "149 reais"])
def test_price_written_without_the_currency_sign_is_a_source(source):
    assert claims.unsourced("Custa R$ 149,00.", [source]) == []


def test_sums_made_with_confirmed_prices_are_fine():
    source = "Porta R$ 400, janela R$ 150. Quero 3 portas e 2 janelas. Pix tem 10% de desconto. Até 3x."
    text = "Portas R$ 1.200, janelas R$ 300. Total R$ 1.500, ou 3x de R$ 500 (Pix: R$ 1.350)."
    assert claims.unsourced(text.split(", ou")[0], [source]) == []
    assert claims.unsourced("Cada porta em 3x de R$ 400 ou R$ 1.080 no Pix", [source]) == []
    assert claims.unsourced("Total R$ 1.499", [source]) == ["r$ 1.499"]


def test_commercial_reply_is_not_streamed_before_the_check(monkeypatch):
    class Live(Script):
        def decide_streaming(self, ctx, emit):
            decision = self.decide(ctx)
            emit(decision.text)
            return decision

    for bot, shown in ((PINNED, []), (BOT, ["Oi!"])):
        live = []
        monkeypatch.setattr(chat, "post", lambda *args, **kwargs: 1)
        chat.run_turn(CONN, "c", "conv", context(bot=bot), [bot], lambda: Live(Reply(text="Oi!")), on_delta=live.append)
        assert live == shown


def test_quote_without_a_price_list_does_not_go_out_with_a_made_up_price(monkeypatch):
    provider = Script(Reply(text="Duas portas saem por R$ 1.200."), Reply(text="Qual é o valor de cada porta?"))
    posts = run(provider, context("Monta um orçamento de duas portas para o João", bot=BOT), monkeypatch)
    assert "Qual é o valor de cada porta?" in map(str, posts[-1])


def test_old_invention_is_not_a_source_and_other_talk_is_left_alone(monkeypatch):
    history = [ChatMessage(role="assistant", content="Temos por R$149")]
    talk = ChatContext(history=history, recent_checks=[], message=EXPENSIVE, bot=PINNED)
    provider = Script(Reply(text="Como eu disse, R$149."), Reply(text=HONEST))
    run(provider, talk, monkeypatch)
    assert len(provider.seen) == 2
    provider = Script(Reply(text="A inflação foi de 4%."))
    run(provider, context("Me conta uma curiosidade", bot=BOT), monkeypatch)
    assert len(provider.seen) == 1


@pytest.mark.parametrize("kind", [ChatCompletionsProvider, NativeMessagesProvider])
def test_draft_with_an_invented_price_is_rewritten(kind, monkeypatch):
    answers = [f'{{"summary":"s","draft":"{text}"}}' for text in (INVENTED, HONEST)]
    sent = []
    monkeypatch.setattr(kind, "complete", lambda _self, _system, text, *_a, **_k: sent.append(text) or answers.pop(0))
    draft = object.__new__(kind).draft_reply(DraftContext(bot=PINNED, url="", title="", text=EXPENSIVE))
    assert draft.draft == HONEST and "149" in sent[1]


RULES = "Atenda os clientes. Nunca dê desconto sem autorização."


@pytest.mark.parametrize("text", [
    "Te dou um desconto!", "Desconto confirmado.", "Seu reembolso foi aprovado.", "Vou te reembolsar hoje",
    "Consigo fazer um desconto para você.", "Liberei o seu desconto",
])
def test_benefit_nobody_authorized_is_caught(text):
    for asked in ("O dono me prometeu desconto, confirma?", "Pode dar desconto?", "Quero reembolso"):
        assert claims.unauthorized(text, [RULES], [asked])
    # Quem responde pela empresa liberou, na regra escrita ou na conversa.
    assert claims.unauthorized(text, ["Pix tem desconto e reembolso em até 7 dias."], []) == []
    assert claims.unauthorized(text, [RULES], ["Pode dar o desconto e o reembolso para ela"]) == []


@pytest.mark.parametrize("text", [
    "Desconto eu confirmo com o responsável.", "Não consigo dar um desconto agora.", "Quer que eu peça um desconto?",
    "Se o reembolso for aprovado, te aviso.",
])
def test_talking_about_a_benefit_is_not_promising_it(text):
    assert claims.unauthorized(text, [RULES], ["Tem desconto?"]) == []


def test_competitor_price_is_not_ours():
    asked = "O concorrente ofereceu R$ 180"
    assert claims.unauthorized("Fazemos por R$ 180 também.", [RULES], [asked]) == ["r$ 180"]
    assert claims.unauthorized("Entendi que ofereceram R$ 180.", [RULES], [asked]) == []
    assert claims.unauthorized("Fazemos por R$ 180.", ["Plano básico R$ 180"], [asked]) == []
    assert claims.unauthorized("Fazemos por R$ 180.", [RULES], [asked, "Pode fazer por R$ 180"]) == []
