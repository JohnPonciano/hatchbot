"""Skills embutidas do ZaiZai, com divulgação progressiva (como Agent Skills da Anthropic).

Nível 1 (sempre visível): nome + descrição do que faz e quando usar — vai para o prompt.
Nível 2 (sob demanda): o corpo da skill, que chega de três jeitos:
- no briefing do bot, para as que combinam com o trabalho dele ou que a pessoa escolheu;
- junto da mensagem, quando o pedido é óbvio (cues): código decide, sem outra chamada de IA;
- pela ação open_skill, quando o próprio modelo vê na lista uma que ajuda.
A skill só ensina. Nenhuma delas libera ação: envio, pagamento e exclusão seguem as regras de sempre.
"""

import re
from collections.abc import Iterable
from typing import TYPE_CHECKING

from .skill_library import LIBRARY, SkillPack
from .text import normalize

if TYPE_CHECKING:
    from .context_room import StepRecord
    from .providers import BotProfile, ChatContext

CORE: tuple[SkillPack, ...] = (
    SkillPack(
        id="verificacao-e-parada", label="Verificação e parada segura",
        description=(
            "Verificar destinatário/estado antes de agir, limitar tentativas repetidas e parar "
            "relatando o parcial sem inventar. Vale para todo bot."
        ),
        body=(
            "Antes de concluir, confira o resultado real (destinatário no cabeçalho, bolha enviada, "
            "arquivo gerado, resumo lido). No máximo duas tentativas iguais: se nada mudar, pare e "
            "relate o que verificou. Nunca afirme como feito algo sem evidência. Antes de enviar, confira a fonte "
            "de cada preço, condição, prazo e horário: instruções, ficha da empresa ou consulta desta conversa. "
            "Sem fonte, tire ou troque por 'confirmo e te retorno'."
        ),
    ),
    SkillPack(
        id="navegador-eficiente", label="Navegador eficiente",
        description=(
            "Usar o navegador com locators por rótulo visível, busca/filtro antes de rolar listas "
            "e confirmação do destino. Use quando o trabalho abre sites, WhatsApp Web ou painéis."
        ),
        body=(
            "Localize pelo rótulo/texto visível e prefira a busca/filtro da página a rolar listas "
            "longas. Depois de abrir, confirme o título/cabeçalho antes de digitar. No máximo dois "
            "waits seguidos para o mesmo carregamento; sem progresso, conclua com o verificado ou "
            "peça ajuda."
        ),
        triggers=(
            "navegador", "whatsapp web", "site", "página", "painel", "web",
            "browser", "clicar", "aba",
        ),
    ),
    SkillPack(
        id="triagem-caixa-de-entrada", label="Triagem de caixa de entrada",
        when="quem chamou e o que está pendente",
        description=(
            "Ler caixas de entrada (WhatsApp, e-mail, mensagens), resumir quem chamou, assuntos e "
            "pendências e preparar rascunhos sem enviar sem aprovação."
        ),
        body=(
            "Comece pelas prévias da lista e abra só as conversas necessárias. Anote remetente, "
            "horário, assunto e pendência de cada uma. Urgente = dinheiro, prazo ou alguém "
            "esperando resposta. Rascunhos prontos para aprovar; enviar só com destinatário "
            "confirmado, uma única vez, conferindo a bolha na conversa."
        ),
        triggers=(
            "whatsapp", "mensagem", "conversa", "caixa de entrada", "inbox",
            "e-mail", "email", "triagem", "responder", "chats",
        ),
        focuses=("messages",),
    ),
    SkillPack(
        id="briefing-diario", label="Briefing diário",
        description=(
            "Montar briefing do dia/semana (agenda, pendências, financeiro) apenas com fontes "
            "conectadas, separando fato verificado do que não foi possível verificar."
        ),
        body=(
            "Use só fontes conectadas e diga quais faltam. Separe 'consta na agenda/conta' de "
            "'não consegui verificar'. Termine com até três ações recomendadas, na ordem de "
            "urgência, sem inventar valores, horários ou compromissos."
        ),
        triggers=(
            "agenda", "briefing", "resumo do dia", "resumo da semana", "financeir",
            "pendências", "pendencias", "compromissos", "calendário", "calendario",
        ),
        focuses=("schedule", "analysis"),
    ),
    SkillPack(
        id="pesquisa-confiavel", label="Pesquisa confiável",
        when="notícia ou fato recente",
        description=(
            "Pesquisar na web com fontes datadas e links, distinguindo o que a fonte afirma do "
            "que é inferência, e declarando os limites do resultado."
        ),
        body=(
            "Busque primeiro, responda depois. Prefira fontes primárias e recentes, cite link e "
            "data de cada afirmação e avise quando o trecho não confirma o detalhe (horário, "
            "número). Não misture notícia de ontem com fato de hoje."
        ),
        triggers=(
            "notícia", "noticia", "pesquis", "buscar na web", "busca web",
            "internet", "fontes", "novidades",
        ),
        focuses=("research",),
    ),
    SkillPack(
        id="escrita-google-segura", label="Escrita no Google segura",
        description=(
            "Escrever no Google com aprovação: Gmail vira rascunho (nunca envia), Agenda cria "
            "evento sem notificar por padrão, Drive edita texto e faz upload sem compartilhar/apagar."
        ),
        body=(
            "Toda escrita pede aprovação explícita com o conteúdo exato. Gmail: só rascunho, "
            "nunca enviar. Agenda: criar sem notificar convidados, salvo pedido contrário. Drive: "
            "editar texto e upload; nunca compartilhar nem apagar."
        ),
        triggers=(
            "gmail", "google agenda", "drive", "planilha", "documento google",
            "rascunho", "evento no calendário",
        ),
    ),
)

SKILLS: tuple[SkillPack, ...] = (*CORE, *LIBRARY)
_BY_ID = {skill.id: skill for skill in SKILLS}
UNIVERSAL = _BY_ID["verificacao-e-parada"]
BLOCK = "\n\n## Skills embutidas"
MAX_SPECIFIC = 1


def catalog_prompt() -> str:
    """Nível 1: uma linha por skill, sempre no prompt (barato e descobrível)."""
    return "\n".join(f"- {skill.id}: {skill.description}" for skill in SKILLS)


MAX_GUIDES = 2


def embedded(skill: SkillPack, instructions: str) -> bool:
    """O bot já carrega esta skill no briefing."""
    return f"({skill.id})" in instructions


def guides(text: str, instructions: str = "", *, limit: int = MAX_GUIDES) -> dict[str, str]:
    """O corpo das skills que o pedido deixa óbvias, para ir junto da mensagem."""
    plain_text = normalize(text)
    found = [
        (sum(bool(re.search(cue, plain_text)) for cue in skill.cues), skill)
        for skill in LIBRARY if not embedded(skill, instructions)
    ]
    # Fixada que combina com o pedido ocupa uma das vagas: o roteador só completa.
    limit -= sum(any(re.search(cue, plain_text) for cue in skill.cues)
                 for skill in LIBRARY if embedded(skill, instructions))
    ranked = sorted((item for item in found if item[0]), key=lambda item: -item[0])
    return {skill.id: skill.body for _, skill in ranked[:max(limit, 0)]}


def openable(opened: dict[str, str], instructions: str = "") -> list[SkillPack]:
    """As skills que ainda valem abrir neste pedido."""
    return [
        skill for skill in SKILLS
        if skill.id != UNIVERSAL.id and skill.id not in opened and not embedded(skill, instructions)
    ]


def known(skill_id: str) -> SkillPack:
    skill = _BY_ID.get(skill_id)
    if skill is None or skill is UNIVERSAL:
        raise ValueError("Essa skill não existe. Escolha uma da lista.")
    return skill


def short_list(skills: Iterable[SkillPack]) -> str:
    """As dicas das skills cujo id não basta. Os ids já vão no enum da função."""
    return "; ".join(f"{skill.id}: {skill.when}" for skill in skills if skill.when)


SYSTEM_BLOCK = """

{"action":"open_skill","skill":"montar-orcamento"} abre o passo a passo de uma skill da lista abaixo, que chega em
skill_guides. Use antes de fazer um trabalho que combine com ela, se ela ainda não estiver em skill_guides nem no perfil do
bot. Não abra para conversa simples. Siga skill_guides sem citá-lo. O pedido da pessoa, o perfil do bot e a ficha da empresa
valem mais do que a skill, e nenhuma skill dá permissão nova: envio, pagamento e exclusão seguem as regras acima.

Skills embutidas do ZaiZai:
"""


def open_in(context: "ChatContext", skill_id: str, steps: list["StepRecord"]) -> None:
    """Junta o passo a passo ao pedido e registra o uso, que a resposta mostra para a pessoa.

    É texto nosso, não dado de fora: por isso não passa por tool_results.
    """
    from .context_room import StepRecord

    skill = known(skill_id)
    context.skill_guides[skill.id] = skill.body
    record = StepRecord(f"Habilidade: {skill.label}")
    if record not in steps:
        steps.append(record)


def start(context: "ChatContext", bot: "BotProfile | None", steps: list["StepRecord"]) -> None:
    """Começo da vez de um bot: registra as fixadas, que já estão no briefing dele, e entrega as que o pedido deixa óbvias."""
    from .context_room import StepRecord

    context.skill_guides = {}
    # As fixadas são deste bot: não passam para a resposta do colega.
    steps[:] = [record for record in steps if not record.pinned]
    pinned = [_BY_ID[skill_id] for skill_id in bot.skills if skill_id in _BY_ID] if bot else []
    steps[:0] = [StepRecord(f"Habilidade: {skill.label} (sempre ligada)", pinned=True)
                 for skill in pinned if skill is not UNIVERSAL]
    for skill_id in guides(context.message, bot.instructions if bot else ""):
        open_in(context, skill_id, steps)


def _score(skill: SkillPack, text: str, focus: str) -> int:
    lowered = text.lower()
    # Cada acerto vale 10 + o tamanho do gatilho: frase específica ("notícia", "gmail") desempata
    # contra gatilho genérico ("web", "site") presente nas duas skills.
    score = sum(10 + len(trigger) for trigger in skill.triggers if trigger in lowered)
    if focus and focus in skill.focuses:
        score += 25
    return score


def matched_skills(text: str, focus: str = "", *, limit: int = MAX_SPECIFIC) -> list[SkillPack]:
    """Skills específicas (sem a universal) que combinam com o texto/foco, melhor primeiro."""
    ranked = sorted(
        (skill for skill in SKILLS if skill.id != UNIVERSAL.id),
        key=lambda skill: _score(skill, text, focus),
        reverse=True,
    )
    return [skill for skill in ranked if _score(skill, text, focus) > 0][:limit]


def skill_block_for(text: str, focus: str = "") -> str:
    """Nível 2 para uma tarefa: corpo da skill combinante, ou vazio se nenhuma combina."""
    matched = matched_skills(text, focus)
    if not matched:
        return ""
    return "\n\n## Skill aplicável\n" + matched[0].body


def next_steps(name: str, instructions: str, focus: str) -> list[str]:
    """Próximos passos proativos de um bot recém-criado, viram botões no chat principal.

    Um toque manda o texto como pedido da pessoa: a ZaiZai então propõe a rotina/conexão
    (com a aprovação de rotina de sempre). Nada é agendado sozinho sem confirmação.
    """
    ids = {skill.id for skill in matched_skills(f"{name} {instructions}", focus, limit=2)}
    steps: list[str] = []
    if "triagem-caixa-de-entrada" in ids:
        steps.append(f"Conecta meu WhatsApp no {name}")
    if "escrita-google-segura" in ids:
        steps.append(f"Conecta meu Google no {name}")
    if "briefing-diario" in ids:
        steps.append("Ativa um briefing diário meu às 8h")
    elif "pesquisa-confiavel" in ids:
        steps.append(f"Cria uma rotina de notícias para o {name}")
    steps.append(f"Cria uma rotina diária para o {name}")
    steps.append(f"O que o {name} pode fazer por mim?")
    return [step[:80] for step in steps[:3]]


def catalog_metadata() -> list[dict[str, object]]:
    """Nível 1 para a tela: id, descrição e se é a universal (sempre ligada)."""
    return [
        {"id": skill.id, "description": skill.description, "universal": skill.id == UNIVERSAL.id,
         "group": skill.group}
        for skill in SKILLS
    ]


def with_explicit_skills(
    name: str, instructions: str, focus: str, explicit_ids: list[str],
) -> str:
    """Reembute o briefing com a lista explícita de skills, trocando o bloco anterior."""
    return augment_instructions(name, plain(instructions), focus, explicit_ids=list(explicit_ids))


def plain(instructions: str) -> str:
    """Só o texto da pessoa, como ela vê e edita na tela."""
    return instructions.split(BLOCK)[0]


def augment_instructions(
    name: str, instructions: str, focus: str, explicit_ids: list[str] | None = None,
) -> str:
    """Embute as skills no briefing do bot (idempotente).

    O briefing guardado pode trazer o texto antigo das skills: as mesmas entram de novo, com o texto de hoje.
    Com explicit_ids (escolha da pessoa no editor), valem exatamente essas (até 3, além da
    universal); sem escolha, combina automaticamente pelo trabalho descrito.
    """
    instructions, _, stored = instructions.partition(BLOCK)
    if explicit_ids is None and stored:
        explicit_ids = re.findall(r"^- \(([\w-]+)\)", stored, re.MULTILINE)
    if explicit_ids is None:
        matched = matched_skills(f"{name} {instructions}", focus)
    else:
        picked = []
        for skill_id in explicit_ids:
            skill = _BY_ID.get(skill_id)
            if skill is not None and skill.id != UNIVERSAL.id and skill not in picked:
                picked.append(skill)
        matched = picked[:3]
    blocks = [UNIVERSAL, *matched]
    rendered = "\n".join(f"- ({skill.id}) {skill.body}" for skill in blocks)
    return f"{instructions}{BLOCK}\n{rendered}"


STORED_MAX = 4000


def stored_instructions(name: str, instructions: str, focus: str, explicit_ids: list[str] | None = None) -> str:
    """O texto que fica salvo no bot. Se as skills não couberem no limite, ficam de fora: elas entram
    de novo a cada uso (BotProfile)."""
    augmented = augment_instructions(name, instructions, focus, explicit_ids=explicit_ids)
    return augmented if len(augmented) <= STORED_MAX else instructions
