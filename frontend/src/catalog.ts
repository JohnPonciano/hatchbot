import type { BotColor, BotFocus, BotInput, BotShape, BotTone, AutonomyLevel, ModelTier } from './api'

export const focuses: Record<BotFocus, { label: string; description: string; template: string }> = {
  messages: {
    label: 'Mensagens',
    description: 'Lê o WhatsApp e outras conversas, diz quem precisa de resposta e rascunha as mensagens.',
    template: 'Abra o WhatsApp Web e leia as conversas não respondidas. Me diga quem está esperando resposta e o que cada pessoa quer. Rascunhe as respostas e só envie depois que eu aprovar.',
  },
  schedule: {
    label: 'Agenda',
    description: 'Confirma, remarca e lembra horários com seus clientes, sempre com o seu OK.',
    template: 'Cuide da minha agenda. Confirme os horários do dia seguinte, ajude a remarcar quando alguém pedir e me mostre cada mensagem antes de enviar.',
  },
  sales: {
    label: 'Vendas',
    description: 'Acompanha orçamentos e clientes que sumiram e prepara o próximo contato.',
    template: 'Acompanhe os orçamentos que enviei. Me avise de quem não respondeu há mais de 3 dias e prepare uma mensagem de retorno para eu revisar.',
  },
  research: {
    label: 'Pesquisa',
    description: 'Busca na internet e nos seus apps e traz o que encontrou, com as fontes.',
    template: 'Pesquise o que eu pedir, compare as opções e me traga um resumo curto com os links das fontes.',
  },
  analysis: {
    label: 'Análise',
    description: 'Lê planilhas, relatórios e o que a equipe trouxe e resume o que importa.',
    template: 'Leia o material que eu ou a equipe trouxermos e resuma em tópicos: o que mudou, o que está pendente e o que eu preciso decidir.',
  },
  followup: {
    label: 'Acompanhamento',
    description: 'Fica de olho em algo e te avisa quando precisar, no horário que você pedir.',
    template: 'Fique de olho no que eu pedir e me avise quando algo mudar. Proponha um horário para checar de novo e espere minha confirmação.',
  },
  custom: {
    label: 'Do meu jeito',
    description: 'Você descreve o trabalho com as suas palavras.',
    template: '',
  },
}
export const focusOptions = Object.keys(focuses) as BotFocus[]

export const tones: Record<BotTone, { label: string; sample: string }> = {
  direct: { label: 'Direto', sample: '3 clientes esperando resposta. Quer ver os rascunhos?' },
  friendly: { label: 'Amigável', sample: 'Oi! Dei uma olhada e 3 clientes estão esperando você.' },
  formal: { label: 'Formal', sample: 'Há três mensagens aguardando resposta. Deseja revisar os rascunhos?' },
  playful: { label: 'Divertido', sample: 'Missão cumprida! Achei 3 clientes querendo papo.' },
}
export const toneOptions = Object.keys(tones) as BotTone[]

export const colors: Record<BotColor, { label: string; hex: string }> = {
  teal: { label: 'Turquesa', hex: '#4fb8a4' },
  violet: { label: 'Violeta', hex: '#8b5cf6' },
  pink: { label: 'Rosa', hex: '#ec4899' },
  sky: { label: 'Azul', hex: '#3b82f6' },
  moss: { label: 'Verde', hex: '#4ade80' },
  ember: { label: 'Laranja', hex: '#f97316' },
  gold: { label: 'Amarelo', hex: '#facc15' },
  pearl: { label: 'Pérola', hex: '#e7e5e4' },
}
export const colorOptions = Object.keys(colors) as BotColor[]

export const shapes: Record<BotShape, string> = {
  round: 'Bolinha', square: 'Quadrado', flower: 'Flor', star: 'Estrela', clover: 'Trevo', bean: 'Feijão',
}
export const shapeOptions = Object.keys(shapes) as BotShape[]

export const nameIdeas = ['Lia', 'Tito', 'Bia', 'Radar', 'Faísca', 'Eco']

export const emptyProfile: BotInput = {
  name: '', focus: 'messages', tone: 'friendly', color: 'teal', shape: 'round', instructions: focuses.messages.template,
}

/** Nível do modelo: a pessoa escolhe o nível; o servidor decide qual modelo está por trás. */
export const modelTiers: Record<ModelTier, { label: string; hint: string }> = {
  auto: { label: 'Automático', hint: 'O ZaiZai escolhe a cada mensagem: Rápido para o simples, Avançado para análises e documentos. Tem um teto por mês.' },
  rapido: { label: 'Rápido', hint: 'Respostas do dia a dia, curtas e baratas. O modo agente usa o Equilibrado.' },
  equilibrado: { label: 'Equilibrado', hint: 'Bom para quase tudo, inclusive navegar sozinho.' },
  avancado: { label: 'Avançado', hint: 'Respostas mais caprichadas para análises e textos difíceis. Gasta mais créditos.' },
}
export const tierOptions = Object.keys(modelTiers) as ModelTier[]

/** O que o bot sabe conferir sozinho no computador dele. Fora disso, qualquer site https. */
export const checkApps: Record<string, string> = {
  whatsapp: 'WhatsApp',
  instagram: 'Instagram',
  linkedin: 'LinkedIn',
  x: 'X',
  facebook: 'Facebook',
  tiktok: 'TikTok',
  gmail: 'Gmail',
}

export function checkTargetLabel(target: string) {
  if (checkApps[target]) return checkApps[target]
  try {
    return new URL(target).hostname.replace(/^www\./, '')
  } catch {
    return target
  }
}

export const skillLabels: Record<string, string> = {
  'verificacao-e-parada': 'Verificação e parada segura',
  'navegador-eficiente': 'Navegador eficiente',
  'triagem-caixa-de-entrada': 'Triagem de caixa de entrada',
  'briefing-diario': 'Briefing diário',
  'pesquisa-confiavel': 'Pesquisa confiável',
  'escrita-google-segura': 'Escrita no Google segura',
  'reclamacao-e-troca': 'Reclamação e troca',
  'cliente-achou-caro': 'Cliente achou caro',
  'cobranca-educada': 'Cobrar com educação',
  'marcar-e-remarcar': 'Marcar e remarcar horário',
  'chamar-de-volta': 'Chamar de volta quem sumiu',
  'montar-orcamento': 'Montar orçamento',
  'pedir-avaliacao': 'Pedir avaliação',
  'preco-e-fechamento': 'Responder preço e fechar',
  'gmail': 'Gmail',
  'google-agenda': 'Google Agenda',
  'planilhas': 'Planilhas',
  'documentos-e-apresentacoes': 'Documentos e apresentações',
  'pesquisa-ampla': 'Pesquisa ampla',
  'metas-da-empresa': 'Metas da empresa',
}

export const skillGroups = [
  { id: 'atendimento', label: 'Vendas e atendimento' },
  { id: 'trabalho', label: 'Trabalho do dia a dia' },
] as const

/** O texto do servidor é escrito para a IA; este é para a pessoa. */
export const skillHints: Record<string, string> = {
  'verificacao-e-parada': 'Confere o resultado antes de dizer que terminou e para, em vez de insistir ou inventar.',
  'navegador-eficiente': 'Acha botões e buscas mais rápido em sites, painéis e no WhatsApp.',
  'triagem-caixa-de-entrada': 'Lê mensagens e e-mails, resume quem chamou e prepara as respostas para você aprovar.',
  'briefing-diario': 'Resume o dia ou a semana só com o que está conectado e diz o que não conseguiu conferir.',
  'pesquisa-confiavel': 'Pesquisa na web com link e data de cada fonte.',
  'escrita-google-segura': 'Escreve no Gmail, na Agenda e no Drive com a sua aprovação. No Gmail, só rascunho.',
  'reclamacao-e-troca': 'Acalma o cliente, junta o que falta e encaminha a troca. Reembolso só com o seu sim.',
  'cliente-achou-caro': 'Entende o motivo, mostra o que está incluído e oferece uma saída. Desconto só com a sua autorização.',
  'cobranca-educada': 'Lembra o pagamento com respeito e no tom certo para cada atraso, sem ameaça.',
  'marcar-e-remarcar': 'Oferece horários de verdade, confirma os detalhes e evita choque na agenda.',
  'chamar-de-volta': 'Prepara uma mensagem para cada cliente que sumiu, com um motivo real. Sem disparo em massa.',
  'montar-orcamento': 'Junta itens, prazo e pagamento, faz a conta e entrega pronto para enviar.',
  'pedir-avaliacao': 'Pede a opinião na hora certa e ajuda a responder às avaliações.',
  'preco-e-fechamento': 'Responde o preço sem enrolar e leva a conversa até o pedido ou o horário.',
  'gmail': 'Acha o e-mail certo, resume o que pede resposta e deixa o rascunho pronto.',
  'google-agenda': 'Mostra seus compromissos, acha horário livre e cria eventos sem conflito.',
  'planilhas': 'Monta, corrige e analisa planilhas com a conta conferida.',
  'documentos-e-apresentacoes': 'Escreve contratos, relatórios e slides e avisa o que falta preencher.',
  'pesquisa-ampla': 'Compara opções em várias fontes e termina com uma recomendação.',
  'metas-da-empresa': 'Transforma um objetivo em meta com número e prazo e acompanha toda semana.',
}

/** O que cada nível de autonomia faz sozinho. Pagar e apagar pedem confirmação em todos. */
export const autonomyLevels: Record<AutonomyLevel, { label: string; hint: string }> = {
  ask: { label: 'Pergunta antes', hint: 'Lê e pesquisa por conta própria. Para enviar, alterar ou publicar, mostra um cartão e espera o seu toque.' },
  notify: { label: 'Faz e me avisa', hint: 'Envia e altera por conta própria e conta no chat o que fez. Só pergunta antes de publicar código.' },
  full: { label: 'Faz tudo', hint: 'Envia, altera e publica por conta própria, sem aviso a cada ação.' },
}
export const autonomyOptions: AutonomyLevel[] = ['ask', 'notify', 'full']
