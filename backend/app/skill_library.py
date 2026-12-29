"""As skills de trabalho do ZaiZai: atendimento, vendas e ferramentas do dia a dia.

Cada uma é um passo a passo escrito por nós. Ela só ensina: enviar, pagar e apagar continuam
pedindo autorização, e a ficha da empresa e as instruções do bot valem mais do que o texto daqui.

when: a dica que o modelo sempre vê ao lado do id. Só quando o id não basta: ela é paga em toda mensagem.
Todas são playbooks em playbooks/*.md, com as mesmas seções, e têm avaliação em evals/playbooks.yaml: sem cenário,
o portão (python -m evals.gate) reprova.

cues: expressões (sem acento, em minúsculas) que deixam o pedido óbvio. Quando uma aparece, o corpo
já vai junto da mensagem, sem gastar outra chamada. Na dúvida, deixe de fora: o modelo ainda pode abrir.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

Group = Literal["atendimento", "trabalho"]


@dataclass(frozen=True)
class SkillPack:
    id: str
    description: str
    body: str
    triggers: tuple[str, ...] = ()
    focuses: tuple[str, ...] = ()
    label: str = ""
    when: str = ""
    cues: tuple[str, ...] = ()
    group: Group = "trabalho"
    # Fala de dinheiro ou horário com o cliente: claims.py confere a fonte de cada número da resposta.
    sourced: bool = False
    # Conectores do catálogo que este playbook ensina a usar. Conector novo precisa estar em algum (evals/gate.py).
    apps: tuple[str, ...] = ()


SOURCED_RULE = (
    "\nRegra fixa: só cite preço, pacote, forma de pagamento, prazo ou horário que esteja nas instruções do bot, na ficha "
    "da empresa ou numa consulta desta conversa. Sem fonte, não estime nem diga 'a partir de': responda que vai "
    "confirmar com o responsável e avise a pessoa do que falta."
)


PLAYBOOKS = Path(__file__).with_name("playbooks")
# As seções que todo playbook precisa ter, na ordem em que o modelo lê.
SECTIONS = ("Quando usar", "Quando não usar", "Colete", "Passos", "Regras", "Saída", "Se faltar informação",
            "Bons exemplos", "Exemplo ruim")


def sections(skill_id: str) -> dict[str, str]:
    """O playbook da skill, por seção."""
    text = (PLAYBOOKS / f"{skill_id}.md").read_text(encoding="utf-8")
    parts = [part.partition("\n") for part in text.split("\n## ")[1:]]
    return {title.strip(): content.strip() for title, _, content in parts}


def playbook(skill_id: str, *, sourced: bool = False, only: tuple[str, ...] = SECTIONS[1:]) -> str:
    """O que vai para o modelo. "Quando usar" fica de fora: quando o texto chega, a skill já foi escolhida."""
    found = sections(skill_id)
    if tuple(found) != SECTIONS:
        raise ValueError(f"Playbook {skill_id}: use as seções {', '.join(SECTIONS)}, nesta ordem.")
    return "\n".join(f"{title}: {found[title]}" for title in only) + (SOURCED_RULE if sourced else "")


LIBRARY: tuple[SkillPack, ...] = (
    SkillPack(
        id="reclamacao-e-troca", label="Reclamação e troca", group="atendimento", sourced=True,
        description="Acalmar o cliente, entender o problema e encaminhar troca, devolução ou reembolso.",
        body=playbook("reclamacao-e-troca", sourced=True),
        cues=(
            r"\breclam(ou|a|ando|acao|acoes)\b", r"\b(quer|quero|pediu|fazer|pedir) (a |uma )?(troca|devolucao|reembolso)\b",
            r"\b(quero|quer|preciso) (trocar|devolver)\b", r"\b(veio|chegou|esta) (com defeito|quebrad[oa]|errad[oa]|estragad[oa])\b",
            r"\bmeu dinheiro de volta\b", r"\bprocon\b", r"\bpessimo (atendimento|servico)\b",
        ),
    ),
    SkillPack(
        id="cliente-achou-caro", label="Cliente achou caro", group="atendimento", sourced=True,
        when="ou pediu desconto",
        description="Responder a quem achou caro ou pediu desconto sem baixar o preço por conta própria.",
        body=playbook("cliente-achou-caro", sourced=True),
        cues=(
            r"\b(achou|achei|ta|esta|muito|meio|ficou|e) (muito |meio |um pouco )?car[oa]\b",
            # Qualquer conversa de desconto: quem diz que "o dono já deu" também precisa da trava.
            r"\bdesconto\b",
            r"\bmais barato\b", r"\bfaz(em)? por menos\b",
        ),
    ),
    SkillPack(
        id="cobranca-educada", label="Cobrar com educação", group="atendimento", sourced=True,
        when="pagamento atrasado",
        description="Lembrar e cobrar pagamento atrasado com respeito, sem ameaça e sem expor o cliente.",
        body=playbook("cobranca-educada", sourced=True),
        cues=(
            r"\bcobr(ar|a|e|anca|ancas|ando) (d?[oae]s? |um |uma |meus |minhas |educad\w* )?(client\w*|pagament\w*|fatura\w*|boleto\w*|mensalidade\w*|parcela\w*|divida\w*|quem|devedor\w*|atrasad\w*)",
            r"\b(pagamento|boleto|fatura|mensalidade|parcela)s? (que |ja |esta |estao |ta |em |de \w+ ){0,3}(atras\w+|vencid\w+|venceu|venceram)\b",
            r"\binadimplen\w+\b", r"\b(nao|ainda nao) pagou\b", r"\bme deve(m|ndo)?\b", r"\b(estou|to) devendo\b",
        ),
    ),
    SkillPack(
        id="marcar-e-remarcar", label="Marcar e remarcar horário", group="atendimento", sourced=True,
        when="horário de cliente", apps=("calendly", "calcom"),
        description="Marcar, remarcar, confirmar e cancelar horário sem chocar compromissos.",
        body=playbook("marcar-e-remarcar", sourced=True),
        cues=(
            r"\b(re)?(marcar|marca|marque|marcou|agendar|agenda) (um |uma |o |a |meu |minha )?(novo |nova |outro |outra )?(horario|consulta|visita|atendimento|sessao|hora|avaliacao)\b",
            r"\b(remarcar|desmarcar|reagendar)\b", r"\b(confirmar|confirmacao d[eao]|cancelar) (o |a |um |uma |minha |meu )?(horario|consulta|visita|atendimento|sessao|agendamento|presenca)\b",
            r"\btem (algum |um )?(horario|vaga)\b",
        ),
    ),
    SkillPack(
        id="chamar-de-volta", label="Chamar de volta quem sumiu", group="atendimento", sourced=True,
        when="cliente que sumiu",
        description="Retomar a conversa com quem sumiu, uma pessoa por vez e com um motivo de verdade.",
        body=playbook("chamar-de-volta", sourced=True),
        cues=(
            r"\bcham(ar|a|e) de volta\b", r"\b(cliente|pessoa|lead|contato|quem)s?\b.{0,25}\b(sumi(u|ram|do|dos)|parou de responder|pararam de responder|nao (volt|respond|apareceu)\w*)\b",
            r"\b(reativar|recuperar|resgatar) (os |as |meus |minhas )?(client|lead|contato)\w*\b", r"\bnao ve(io|m) (no|ha|faz)\b",
        ),
    ),
    SkillPack(
        id="montar-orcamento", label="Montar orçamento", group="atendimento", sourced=True,
        description="Montar um orçamento claro, com itens, condições e validade, usando só preços confirmados.",
        body=playbook("montar-orcamento", sourced=True),
        cues=(r"\borcamentos?\b", r"\bproposta (comercial|de preco|para (o|a) cliente)\b", r"\bcotacao para (o |a |um |uma )?client\w+"),
    ),
    SkillPack(
        id="pedir-avaliacao", label="Pedir avaliação", group="atendimento", sourced=True,
        description="Pedir avaliação no momento certo, sem comprar elogio, e responder às que chegam.",
        body=playbook("pedir-avaliacao", sourced=True),
        cues=(
            r"\b(pedir|pede|peca|pedindo|solicitar|responder|responde) (a |as |uma |por )?(avaliac\w+|depoiment\w+)\b",
            r"\bavaliac\w+ (no|do) google\b",
        ),
    ),
    SkillPack(
        id="preco-e-fechamento", label="Responder preço e fechar", group="atendimento", sourced=True,
        when="cliente perguntou preço",
        description="Responder preço com clareza e levar a conversa até o próximo passo da compra.",
        body=playbook("preco-e-fechamento", sourced=True),
        cues=(
            r"\bquanto (custa|e|fica|sai|ta|esta|cobra\w*)\b", r"\b(qual|quais) (e |o |os |sao )*(preco|valor)(es|s)?\b",
            r"\b(o|perguntou|pergunta|sobre|saber) (o |do |de )?preco\b", r"\bfech(ar|a|o) (a venda|o pedido|negocio|a compra)\b",
            r"\bquero comprar\b",
        ),
    ),
    SkillPack(
        id="gmail", label="Gmail",
        description="Achar o e-mail certo, resumir, organizar e deixar a resposta em rascunho.",
        body=playbook("gmail"),
        cues=(r"\bgmail\b", r"\b(?<!qual )(?<!qual e )(meus?|os|um|o|por|responder|resum\w+|ler|leia) e-?mails?\b"),
    ),
    SkillPack(
        id="google-agenda", label="Google Agenda",
        description="Ler a agenda, achar espaço livre e criar evento sem conflito.",
        body=playbook("google-agenda"),
        cues=(
            r"\b(minha|na|google) agenda\b", r"\bmeus compromissos\b", r"\b(cria|criar|crie|marca|marcar|marque) (um |uma |o |a )?(evento|reuniao|compromisso)\b",
            r"\b(horarios?|tempo) livres?\b",
        ),
    ),
    SkillPack(
        id="planilhas", label="Planilhas",
        description="Ler, montar e analisar planilhas com conta conferida e tabela fácil de usar.",
        body=playbook("planilhas"),
        cues=(r"\bplanilhas?\b", r"\b(excel|xlsx|csv|google sheets)\b", r"\bfluxo de caixa\b"),
    ),
    SkillPack(
        id="documentos-e-apresentacoes", label="Documentos e apresentações",
        when="contrato, relatório, PDF, slides",
        description="Escrever documentos e apresentações prontos para usar, com estrutura e sem enrolação.",
        body=playbook("documentos-e-apresentacoes"),
        cues=(
            r"\b(faz|faca|fazer|cria|crie|criar|monta|monte|montar|escreve|escreva|escrever|gera|gere|gerar|preciso de) (um|uma|o|a|os) (\w+ )?(documento|contrato|relatorio|apresentacao|slides?|pdf|word|powerpoint)\b",
        ),
    ),
    SkillPack(
        id="pesquisa-ampla", label="Pesquisa ampla",
        when="só quando pedem pesquisa ou comparação",
        description="Comparar opções, fornecedores ou mercado com várias fontes, só quando a pessoa pede a pesquisa.",
        body=playbook("pesquisa-ampla"),
        cues=(
            r"\bpesquisa (ampla|completa|de mercado|aprofundada|profunda)\b", # Pedido no imperativo ou infinitivo: "achei caro, o concorrente…" é cliente reclamando, não pesquisa.
            r"\b(compar|levant|pesquis)(a|e|ar) (?!com\b)[^.,;?!]{0,30}\b(fornecedor|concorrent|opco)\w*\b",
            r"\b(ach|encontr|procur)(a|e|ar) (?!que\b)[^.,;?!]{0,30}\b(fornecedor|opco)\w*\b",
            r"\bestudo de mercado\b",
        ),
    ),
    SkillPack(
        id="metas-da-empresa", label="Metas da empresa",
        description="Transformar um objetivo em meta com número e prazo e acompanhar toda semana.",
        body=playbook("metas-da-empresa"),
        cues=(r"\bmetas?\b(?!\s*(ads|business|ai|pixel|api|verified|platforms))",),
    ),
)
