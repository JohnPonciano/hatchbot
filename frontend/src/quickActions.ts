import { CalendarClock, Database, Globe, GraduationCap, History, ListChecks, Megaphone, MessageCircle, Plus, Radar, Search, Sparkles, Timer } from 'lucide-react'
import type { Bot } from './api'

// Só para quem cuida de campanha, leads ou CRM.
const prompts = [
  { icon: Megaphone, title: 'Disparos que falharam', content: 'Cruza os leads da campanha com os disparos que falharam e prepara tarefas.' },
  { icon: Database, title: 'Checar o CRM', content: 'Tem lead de formulário que não chegou no CRM?' },
  { icon: Timer, title: 'Agendar uma checagem', content: 'Me avisa em dois minutos se ainda tem lead faltando.' },
  { icon: History, title: 'Rever a última checagem', content: 'E o lead de antes?' },
]

export type MagicAction = { icon: typeof Sparkles; title: string; content: string; agent?: boolean; web?: boolean; practice?: boolean }

const practice: MagicAction = { icon: GraduationCap, title: 'Treinar com um cliente de teste', content: '', practice: true }

/** Habilidades fixadas que falam com cliente: o bot atende, mesmo com um trabalho escrito à mão. */
const attends = new Set(['reclamacao-e-troca', 'cliente-achou-caro', 'cobranca-educada', 'marcar-e-remarcar', 'chamar-de-volta',
  'montar-orcamento', 'pedir-avaliacao', 'preco-e-fechamento'])

/** Ações de um toque ("automágicas"): um clique envia, com modo agente/busca quando o trabalho pede. */
export function quickActions(bot: Bot, isPrimary: boolean, whatsapp: boolean): MagicAction[] {
  if (isPrimary) return [
    { icon: Sparkles, title: 'Briefing do meu dia', content: 'Me traz um briefing do meu dia: o que está pendente comigo, quem está esperando minha resposta e o que merece atenção primeiro. Use só o que você consegue verificar e me diga o que não deu para verificar.' },
    whatsapp ? { icon: Radar, title: 'Quem chamou?', content: 'Quem chamou nas minhas conversas recentes e o que está esperando resposta minha? Se precisar, use o Triagem de Mensagens para verificar.' } : practice,
    { icon: Plus, title: 'Criar um bot sob medida', content: 'Quero um bot novo para um trabalho meu. Me faça até duas perguntas rápidas — o que ele faz, onde (site, WhatsApp, e-mail, planilha) e com que frequência — e depois sugira o bot pronto.' },
  ]
  const hay = `${bot.name} ${bot.instructions}`.toLowerCase()
  const messages = bot.focus === 'messages' || /whats|mensag|triagem|inbox|e-mail|email/.test(hay)
  // Antes de conectar, o atalho é treinar: pedir para ler o WhatsApp só daria erro.
  if (!whatsapp && (messages || bot.skills?.some(id => attends.has(id)))) return [
    practice,
    { icon: MessageCircle, title: 'Responder um cliente', content: 'Vou colar aqui a mensagem de um cliente. Escreva a resposta com os dados da ficha da empresa e não invente nada.' },
  ]
  if (messages) return [
    { icon: Radar, title: 'Resumo da semana no WhatsApp', agent: true, content: 'Verifique meu WhatsApp já conectado: leia as conversas recentes da última semana (sem enviar nada por enquanto) e me traga um resumo — quem chamou, assuntos principais e pendências.' },
    { icon: ListChecks, title: 'Quem espera resposta?', agent: true, content: 'No meu WhatsApp já conectado, quem está esperando uma resposta minha agora? Mostre só quem realmente está esperando, sem enviar nada.' },
  ]
  if (/agenda|financ|calend/.test(hay)) return [
    { icon: CalendarClock, title: 'Agenda de hoje', content: 'Como está minha agenda de hoje? Use apenas as fontes conectadas e me diga o que não consegui verificar.' },
    { icon: ListChecks, title: 'Pendências da semana', content: 'Quais são minhas pendências desta semana? Liste por urgência, só com o que você consegue verificar nas fontes conectadas.' },
  ]
  if (/notícia|noticia|pesquis|news/.test(hay)) return [
    { icon: Globe, title: 'Notícias de hoje', web: true, content: 'Busque na web as principais notícias de hoje sobre tecnologia e IA no Brasil e resuma em até 5 tópicos, com link e data de cada fonte.' },
    { icon: Search, title: 'Resumo da semana em notícias', web: true, content: 'Busque na web um resumo das principais notícias da semana sobre tecnologia e IA no Brasil, com link e data de cada fonte.' },
  ]
  // Bot de outro assunto começa sem atalhos: sugestão que não é do trabalho dele só confunde.
  return /\b(crm|leads?|campanhas?|disparos?)\b/.test(hay) ? prompts : []
}
