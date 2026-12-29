"""O bot só diz que fez quando algo rodou."""

import pytest

from app import claims, done
from app.providers import ChatContext, ChatMessage, Misstep, Reply, ToolResult, ToolSpec, UseTool


def context(message, **extra):
    return ChatContext(**{"history": [], "recent_checks": [], "message": message, **extra})


def result(tool, server="ZaiZai", **extra):
    return ToolResult(server=server, tool=tool, result="ok", **extra)


@pytest.mark.parametrize(("message", "text"), [
    ("Manda um e-mail para o João", "E-mail enviado!"),
    ("Você pode mandar o orçamento para a Ana?", "Pronto, mandei o orçamento para a Ana."),
    ("Marca uma reunião amanhã às 14h", "Marquei a reunião para amanhã às 14h."),
    ("Coloca o dentista na minha agenda", "Pronto! Coloquei na sua agenda."),
    ("Remarca a visita da Ana", "Feito, a visita está remarcada para sexta."),
    ("Atualiza a planilha de estoque", "Atualizei a planilha."),
    ("Gera um PDF com o contrato", "Segue o contrato em anexo."),
    ("Cria uma meta de vendas", "Criei a meta de 30 vendas."),
    ("Apaga os e-mails antigos", "Apaguei os e-mails antigos."),
    ("Publica esse post no Instagram", "O post foi publicado."),
    ("Paga o boleto da luz", "Paguei o boleto."),
    ("Cria um contrato para o João", "Deixei tudo certo e enviei para o João."),
])
def test_an_action_that_never_ran_goes_back_and_then_is_cut(message, text):
    turn = context(message)
    assert claims.guarded(turn)
    with pytest.raises(Misstep, match=done.MARK) as error:
        claims.require_sources(turn, Reply(text=text))
    turn.tool_results = [result("correcao", error=True).model_copy(update={"result": str(error.value)})]
    fixed = claims.require_sources(turn, Reply(text=f"Olá.\n{text} O protocolo chega amanhã.\nQuer que eu tente?")).text
    assert fixed == f"{done.NOTHING}\n\nOlá.\n\nQuer que eu tente?"


@pytest.mark.parametrize(("message", "text"), [
    # Texto para a pessoa copiar, pergunta, negação e relato do que já foi feito não são promessa.
    ("Escreve uma mensagem para a Ana sobre o pedido", "Oi, Ana! Enviei o orçamento ontem. Viu?"),
    ("Manda um oi para a Ana", 'Posso mandar: "Oi, Ana! Enviei o orçamento ontem."'),
    ("Manda o orçamento para a Ana", "Ainda não enviei. Me passa o número dela?"),
    ("Manda o orçamento para a Ana", "Assim que você aprovar, a mensagem será enviada."),
    ("Você já mandou o orçamento para a Ana?", "Sim, enviei ontem às 15h."),
    ("Que dia você marcou o dentista na minha agenda?", "Marquei para quinta."),
    ("Me manda um resumo das vendas", "Resumo: a loja Norte enviou 30 pedidos."),
    ("Quanto é 2 mais 2?", "4"),
    ("Me manda o resumo do documento da Ana", "O e-mail enviado em 3/12 pede a nota."),
])
def test_normal_answers_pass_untouched(message, text):
    assert claims.require_sources(context(message), Reply(text=text)).text == text


def test_only_a_real_action_counts_as_evidence():
    ask, said = "Manda um e-mail para o João", Reply(text="E-mail enviado!")
    writing = ToolSpec(server="CRM", name="enviar"), result("enviar", "CRM")
    reading = ToolSpec(server="CRM", name="buscar", read_only=True), result("buscar", "CRM")
    for tool, ran, passes in [(*writing, True), (*reading, False), (None, result("web_search"), False),
                              (None, result("code_interpreter"), False), (None, result("browse"), True),
                              (None, result("browse", error=True), False),
                              # Na última etapa as ferramentas já saíram do contexto.
                              (None, result("email_consultar", "Google pessoal"), False)]:
        turn = context(ask, tools=[tool] if tool else [], tool_results=[ran])
        if passes:
            assert claims.require_sources(turn, said) is said
        else:
            with pytest.raises(Misstep):
                claims.require_sources(turn, said)


def test_code_proves_a_file_but_not_a_message():
    ran = [result("code_interpreter")]
    for text in ("Segue a planilha em anexo.", "Gerei a planilha.", "Mandei a planilha em anexo."):
        file = Reply(text=text)
        assert claims.require_sources(context("Gera uma planilha das vendas", tool_results=ran), file) is file


@pytest.mark.parametrize("text", [
    "Gerei o contrato em PDF e enviei para o João.", "Mandei para o João em anexo.", "Segue em anexo e o e-mail foi enviado."])
def test_a_generated_file_does_not_excuse_a_sending_claim(text):
    with pytest.raises(Misstep):
        claims.require_sources(
            context("Gera um contrato em PDF e envia para o João", tool_results=[result("code_interpreter")]), Reply(text=text))


def test_a_lookup_is_still_a_lookup_when_the_tools_are_gone():
    lookup = UseTool(server="CRM", tool="buscar", arguments={})
    turn = context("Manda um e-mail para o João", tools=[ToolSpec(server="CRM", name="buscar", read_only=True)])
    assert claims.require_sources(turn, lookup) is lookup
    turn.tools, turn.tool_results, turn.last_step = [], [result("buscar", "CRM")], True
    assert claims.require_sources(turn, Reply(text="E-mail enviado!")).text == done.NOTHING


def test_a_teammate_who_did_it_can_be_quoted():
    reply = ChatMessage(role="assistant", bot_name="Tito", content="E-mail enviado para o João.")
    said = Reply(text="O Tito resolveu: e-mail enviado.")
    assert claims.require_sources(context("Manda um e-mail para o João", teammate_replies=[reply]), said) is said


def test_a_yes_keeps_the_request_it_confirms():
    said = [ChatMessage(role="user", content="Manda um e-mail para o João"), ChatMessage(role="assistant", content=done.NOTHING)]
    for yes in ("sim", "Sim, pode mandar!", "tenta de novo"):
        with pytest.raises(Misstep):
            claims.require_sources(context(yes, history=said), Reply(text="E-mail enviado!"))
    thanks = Reply(text="De nada! Marquei para quinta.")
    assert claims.require_sources(context("ok, obrigado", history=said), thanks) is thanks


def test_the_last_step_never_ends_with_a_false_claim():
    turn = context("Manda um e-mail para o João", last_step=True)
    assert claims.require_sources(turn, Reply(text="E-mail enviado!")).text == done.NOTHING
