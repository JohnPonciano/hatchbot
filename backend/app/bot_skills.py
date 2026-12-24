"""Skills embutidas do ZaiZai, com divulgação progressiva (como Agent Skills da Anthropic).

Nível 1 (sempre visível): nome + descrição do que faz e quando usar — vai para o prompt.
Nível 2 (sob demanda): o corpo da skill, embutido no briefing do bot na criação ou na tarefa
delegada, só quando combina com o trabalho. Código determinístico casa a skill; o modelo não
precisa adivinhar nem carregar todas as skills em toda conversa.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class SkillPack:
    id: str
    description: str
    body: str
    triggers: tuple[str, ...] = ()
    focuses: tuple[str, ...] = ()


SKILLS: tuple[SkillPack, ...] = (
    SkillPack(
        id="verificacao-e-parada",
        description=(
            "Verificar destinatário/estado antes de agir, limitar tentativas repetidas e parar "
            "relatando o parcial sem inventar. Vale para todo bot."
        ),
        body=(
            "Antes de concluir, confira o resultado real (destinatário no cabeçalho, bolha enviada, "
            "arquivo gerado, resumo lido). No máximo duas tentativas iguais: se nada mudar, pare e "
            "relate o que verificou. Nunca afirme como feito algo sem evidência."
        ),
    ),
    SkillPack(
        id="navegador-eficiente",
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
        id="triagem-caixa-de-entrada",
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
        id="briefing-diario",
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
        id="pesquisa-confiavel",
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
        id="escrita-google-segura",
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

_BY_ID = {skill.id: skill for skill in SKILLS}
UNIVERSAL = _BY_ID["verificacao-e-parada"]
MAX_SPECIFIC = 1


def catalog_prompt() -> str:
    """Nível 1: uma linha por skill, sempre no prompt (barato e descobrível)."""
    return "\n".join(f"- {skill.id}: {skill.description}" for skill in SKILLS)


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
        {"id": skill.id, "description": skill.description, "universal": skill.id == UNIVERSAL.id}
        for skill in SKILLS
    ]


def with_explicit_skills(
    name: str, instructions: str, focus: str, explicit_ids: list[str],
) -> str:
    """Reembute o briefing com a lista explícita de skills, trocando o bloco anterior."""
    return augment_instructions(name, plain(instructions), focus, explicit_ids=list(explicit_ids))


def plain(instructions: str) -> str:
    """Só o texto da pessoa, como ela vê e edita na tela."""
    return instructions.split("\n\n## Skills embutidas")[0]


def augment_instructions(
    name: str, instructions: str, focus: str, explicit_ids: list[str] | None = None,
) -> str:
    """Embute as skills no briefing do bot (idempotente).

    Com explicit_ids (escolha da pessoa no editor), valem exatamente essas (até 3, além da
    universal); sem escolha, combina automaticamente pelo trabalho descrito.
    """
    if "Skills embutidas" in instructions:
        return instructions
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
    return f"{instructions}\n\n## Skills embutidas\n{rendered}"


STORED_MAX = 4000


def stored_instructions(name: str, instructions: str, focus: str, explicit_ids: list[str] | None = None) -> str:
    """O texto que fica salvo no bot. Se as skills não couberem no limite, ficam de fora: elas entram
    de novo a cada uso (BotProfile)."""
    augmented = augment_instructions(name, instructions, focus, explicit_ids=explicit_ids)
    return augmented if len(augmented) <= STORED_MAX else instructions
