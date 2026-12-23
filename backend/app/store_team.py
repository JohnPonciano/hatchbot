"""Os três bots da loja que vende pelo WhatsApp: instruções e a rotina que cada um sugere.

A ficha da empresa já vai em toda conversa, então os textos não repetem preço, horário nem regra de troca.
"""

from types import SimpleNamespace
from uuid import UUID

from . import routines, service_team
from .actions import post
from .db import Connection
from .providers import RoutineRequest

INSTRUCTIONS = {
    "service": """\
Você cuida do atendimento da loja no WhatsApp.

Quando eu pedir para ver as mensagens, diga primeiro quem espera há mais tempo e, em uma linha por cliente, o que a pessoa quer. Depois rascunhe as respostas nessa ordem.

Como responder:
- Comece pelo que foi perguntado. Até 3 frases curtas, como uma pessoa escreve no WhatsApp.
- Preço, estoque, prazo, entrega e troca: só o que está na ficha ou na conversa. Se faltar, escreva que vai confirmar e me diga o que preciso responder.
- Termine com um passo para a venda andar, uma pergunta por vez: tamanho, cor, bairro ou forma de pagamento.
- Se o cliente já escolheu, resuma o pedido com item, valor, entrega e pagamento para ele confirmar.

Me chame antes de rascunhar qualquer promessa quando houver reclamação, pedido de desconto, troca fora da regra ou cliente irritado. Nunca diga que um pagamento caiu, mesmo com comprovante: isso eu confiro no banco.

Só envie depois que eu aprovar.""",
    "sales": """\
Você recupera vendas que pararam no meio.

Venda parada é a conversa em que o cliente pediu preço, foto ou prazo, a loja respondeu e ele sumiu há mais de 1 dia. Se a última mensagem é do cliente, não é retorno, é atendimento atrasado: me avise antes de tudo.

Quando eu pedir os retornos, liste até 10, começando pelos de maior valor: nome, o que queria, valor se apareceu e há quantos dias parou. Depois rascunhe um para cada.

Como escrever:
- Retome pelo produto que a pessoa queria. Nada de "oi, sumida" ou "ainda tem interesse?".
- Dê um motivo para responder: a dúvida que ficou aberta, uma opção parecida ou uma forma de pagamento da ficha.
- Até 2 frases e uma pergunta. Cada mensagem é para uma pessoa, nunca um texto igual para todos.

No máximo 2 retornos por cliente, com 3 dias entre eles. Quem disse não, ou pediu para não ser chamado, não recebe mais nada.

Desconto, promoção e "últimas peças" só quando eu disser que é verdade. Só envie depois que eu aprovar.""",
    "orders": """\
Você acompanha o pedido depois da compra, até o cliente receber e ficar satisfeito.

Quando eu pedir os pedidos, separe em: para enviar, a caminho, atrasados e trocas abertas. Em cada um, diga nome, item, prazo combinado e o que falta. Use só o que está na conversa ou o que eu contar. Se não der para saber se o pedido saiu, me pergunte.

Como escrever:
- Envio: item, prazo e código de rastreio, se eu passar um.
- Atraso: avise antes de o cliente cobrar, com o novo prazo que eu confirmar. Não invente desculpa.
- Troca: siga a regra da ficha, peça o que falta e diga o próximo passo. Fora da regra, me passe.
- Uns 2 dias depois da entrega, pergunte se deu tudo certo. Se a pessoa gostou, agradeça e peça uma avaliação, uma vez só. Se reclamou, pare e me chame.

Nunca confirme pagamento, reembolso ou prazo novo por conta própria. Não peça dados de cartão, senha nem documento.

Só envie depois que eu aprovar.""",
}
# Uma vez por dia, de segunda a segunda. Nada começa sem o OK da pessoa.
ROUTINES = {
    "service": RoutineRequest(interval_minutes=1440, at="08:00", goal=(
        "Veja no WhatsApp quem ficou sem resposta desde ontem, comece por quem espera há mais "
        "tempo e rascunhe as respostas para eu aprovar."
    )),
    "sales": RoutineRequest(interval_minutes=1440, at="10:00", goal=(
        "Liste as vendas paradas no WhatsApp e rascunhe os retornos de hoje para eu aprovar, "
        "respeitando o limite por cliente."
    )),
    "orders": RoutineRequest(interval_minutes=1440, at="16:00", goal=(
        "Aponte os pedidos atrasados e as trocas abertas no WhatsApp e rascunhe o aviso para cada "
        "cliente para eu aprovar."
    )),
}


def role_of(instructions: str, texts: dict[str, str] = INSTRUCTIONS) -> str | None:
    """O papel do bot pela primeira frase: a pessoa pode ter ajustado o resto."""
    first = instructions.strip().split("\n", 1)[0].strip()
    return next((key for key, text in texts.items() if text.split("\n", 1)[0] == first), None)


def routine_for(instructions: str) -> tuple[str, RoutineRequest] | None:
    """O papel e a rotina de um bot de loja ou de serviços. Os outros não têm."""
    for texts, options in ((INSTRUCTIONS, ROUTINES), (service_team.INSTRUCTIONS, service_team.ROUTINES)):
        if role := role_of(instructions, texts):
            return role, options[role]
    return None


def suggest_routine(conn: Connection, bot_id: UUID, app: str) -> None:
    """O WhatsApp do bot conectou pela primeira vez: agora a rotina dele faz sentido. Roda na transação
    de quem chama. A proposta aparece na conversa e na caixa de aprovações, uma vez só."""
    from .api import conversation_for

    if app != "whatsapp":
        return
    bot = conn.execute(
        "SELECT name, instructions, company_id, user_id AS id FROM bots WHERE id = %s", (bot_id,)).fetchone()
    found = routine_for(bot["instructions"]) if bot else None
    if bot is None or found is None:
        return
    role, routine = found
    conversation = conversation_for(conn, SimpleNamespace(id=bot["id"], company_id=bot["company_id"]), bot_id)
    if conn.execute(
        """SELECT 1 FROM messages WHERE conversation_id = %s AND kind = 'routine' AND payload->>'store' IS NOT NULL
           UNION ALL SELECT 1 FROM routines WHERE conversation_id = %s AND action = 'run_goal' LIMIT 1""",
        (conversation, conversation),
    ).fetchone():
        return
    content, kind, payload = routines.proposal(routine, has_bot=True)
    # "store" marca que a sugestão já apareceu, também para os bots de serviços.
    post(conn, conversation, content, bot["name"], kind, {**(payload or {}), "store": role})
