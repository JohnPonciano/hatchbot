/** Lê o que as ferramentas devolvem (JSON, às vezes cortado) e prepara para mostrar a uma pessoa. */

export type Json = null | boolean | number | string | Json[] | { [key: string]: Json }
export type JsonRecord = { [key: string]: Json }

export const isRecord = (value: unknown): value is JsonRecord =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

/** Fecha um JSON cortado no fim do último item completo. */
function closeCut(text: string) {
  const open: string[] = []
  let quoted = false
  let best = ''
  for (let index = 0; index < text.length; index++) {
    const char = text[index]
    if (quoted) {
      if (char === '\\') index++
      else if (char === '"') quoted = false
      continue
    }
    if (char === '"') quoted = true
    else if (char === '{' || char === '[') open.push(char === '{' ? '}' : ']')
    else if (char === '}' || char === ']') {
      open.pop()
      best = text.slice(0, index + 1) + [...open].reverse().join('')
    } else if (char === ',') best = text.slice(0, index) + [...open].reverse().join('')
  }
  return best
}

/** Devolve o objeto ou a lista que está no texto; undefined quando o texto é só texto. */
export function readData(text: string, cut = false): JsonRecord | Json[] | undefined {
  const fenced = /^```(?:json)?\s*\n([\s\S]*?)\n```$/i.exec(text.trim())
  const body = (fenced ? fenced[1] : text).trim()
  if (!/^[[{]/.test(body)) return undefined
  for (const attempt of cut ? [body, closeCut(body)] : [body]) {
    try {
      const value: unknown = JSON.parse(attempt)
      if (Array.isArray(value) || isRecord(value)) return value as JsonRecord | Json[]
    } catch { /* não é JSON inteiro: tenta fechar o que foi cortado */ }
  }
  return undefined
}

const labels: Record<string, string> = {
  agenda_consultar: 'Consultar a agenda', agenda_criar: 'Criar compromisso', email_consultar: 'Procurar e-mails',
  email_ler: 'Ler e-mail', email_rascunho: 'Criar rascunho de e-mail', email_organizar: 'Organizar e-mail',
  agenda_horarios: 'Ver horários livres', agenda_marcar: 'Marcar cliente', agenda_remarcar: 'Remarcar cliente', agenda_cancelar: 'Cancelar horário',
  servico: 'Serviço', quando: 'Quando', cliente: 'Cliente', telefone: 'Telefone', recado: 'Recado no convite', minutos: 'Duração (min)', convite: 'Convite',
  horarios: 'Horários livres', livres: 'Livres', dia: 'Dia', data: 'Data', resumo: 'Resumo', meeting: 'Reunião',
  tarefas_listar: 'Ver tarefas', drive_buscar: 'Buscar no Drive', drive_ler: 'Ler arquivo do Drive',
  title: 'Título', name: 'Nome', url: 'Link', link: 'Link', type: 'Tipo', status: 'Situação', state: 'Situação',
  description: 'Descrição', date: 'Data', start: 'Início', end: 'Fim', from: 'De', to: 'Para', subject: 'Assunto',
  body: 'Texto', content: 'Conteúdo', text: 'Texto', query: 'Busca', busca: 'Busca', inicio: 'De', fim: 'Até',
  location: 'Local', attachments: 'Anexos', timestamp: 'Data', created_at: 'Criado em', createdat: 'Criado em',
  updated_at: 'Atualizado em', updatedat: 'Atualizado em', due_date: 'Prazo', duedate: 'Prazo', priority: 'Prioridade',
  assignee: 'Responsável', owner: 'Dono', email: 'E-mail', phone: 'Telefone', amount: 'Valor', currency: 'Moeda',
  limit: 'Limite', filters: 'Filtros', filter: 'Filtro', message_id: 'E-mail', scheduleddate: 'Data', deadlinedate: 'Prazo',
}

/** "notion-create-pages" → "Create pages"; os nomes conhecidos ficam em português. */
export function labelOf(name: string, server = '') {
  const known = labels[name.toLowerCase()]
  if (known) return known
  const words = name.replace(/([a-z\d])([A-Z])/g, '$1 $2').replace(/[_\-.]+/g, ' ').trim().split(' ')
  if (words.length > 1 && server.toLowerCase().includes(words[0].toLowerCase())) words.shift()
  const text = words.join(' ').toLowerCase()
  return text.charAt(0).toUpperCase() + text.slice(1)
}

const DAY = /^\d{4}-\d{2}-\d{2}$/
const MOMENT = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/
const MAIL_DATE = /^[A-Z][a-z]{2}, \d{1,2} [A-Z][a-z]{2} \d{4} /
const dayFormat = new Intl.DateTimeFormat('pt-BR', { weekday: 'short', day: 'numeric', month: 'short' })
const yearFormat = new Intl.DateTimeFormat('pt-BR', { day: 'numeric', month: 'short', year: 'numeric' })
const hourFormat = new Intl.DateTimeFormat('pt-BR', { hour: '2-digit', minute: '2-digit' })

function momentOf(value: string) {
  const date = new Date(DAY.test(value) ? `${value}T00:00:00` : value)
  return Number.isNaN(date.getTime()) ? undefined : date
}

function dayText(date: Date) {
  const near = Math.abs(date.getTime() - Date.now()) < 200 * 86_400_000
  return (near ? dayFormat : yearFormat).format(date).replaceAll('.', '')
}

/** Data em português; outros textos voltam como vieram. */
export function friendly(value: string) {
  if (!DAY.test(value) && !MOMENT.test(value) && !MAIL_DATE.test(value)) return value
  const date = momentOf(value)
  if (!date) return value
  return DAY.test(value) ? dayText(date) : `${dayText(date)}, ${hourFormat.format(date)}`
}

/** "ter, 22 de dez, 09:00–10:00"; compromisso de dia inteiro mostra só o dia. */
export function period(start: string, end: string) {
  const from = momentOf(start)
  const until = momentOf(end)
  if (!from || !until || DAY.test(start)) return friendly(start)
  return from.toDateString() === until.toDateString()
    ? `${friendly(start)}–${hourFormat.format(until)}` : `${friendly(start)} até ${friendly(end)}`
}

export const isLink = (value: unknown): value is string => typeof value === 'string' && /^https?:\/\/\S+$/.test(value)

const TITLES = ['title', 'subject', 'summary', 'name', 'nome', 'titulo', 'displayName', 'fullName', 'full_name', 'label', 'text']
const LINKS = ['url', 'htmlLink', 'html_url', 'web_url', 'webUrl', 'permalink', 'permalink_url', 'link', 'webViewLink']
const NOTES = ['snippet', 'description', 'highlight', 'notes', 'preview', 'excerpt', 'descricao']
const HIDDEN = /(^|_|[a-z])(id|ids|uuid|gid|etag|object|cursor|avatar|icon|kind)$/i

export interface Row { title: string; url?: string; when: string; note: string; details: [string, string][]; meeting?: string }

const pick = (item: JsonRecord, keys: string[]) => keys.find(key => typeof item[key] === 'string' && item[key])

/** Um item de lista com nome próprio: compromisso, e-mail, página, tarefa, contato… */
export function rowOf(item: JsonRecord): Row | undefined {
  const title = pick(item, TITLES)
  if (!title) return undefined
  const link = LINKS.find(key => isLink(item[key]))
  const note = pick(item, NOTES.filter(key => key !== title))
  const timed = typeof item.start === 'string' && typeof item.end === 'string'
  const used = new Set([title, link, note, 'meeting', ...(timed ? ['start', 'end'] : []), ...(item.subject ? ['date'] : [])])
  const details = Object.entries(item).filter(([key, value]) => !used.has(key) && !HIDDEN.test(key)
    && (typeof value === 'number' || typeof value === 'string' && value !== '' && value.length <= 80 && !isLink(value)))
    .slice(0, 3).map(([key, value]): [string, string] => [labelOf(key), typeof value === 'number' ? value.toLocaleString('pt-BR') : friendly(String(value))])
  return {
    title: String(item[title]), url: link && String(item[link]), note: note ? String(item[note]) : '', details,
    when: timed ? period(String(item.start), String(item.end)) : item.subject && typeof item.date === 'string' ? friendly(item.date) : '',
    meeting: isLink(item.meeting) ? item.meeting : undefined,
  }
}

const PAGING = /^(has_?more(items)?|(next|prev|previous|start|end)?_?(page|cursor|page_?token|url)|page_?size|per_?page|total(_?\w+)?|\w*_?count|limit|offset|object|kind|type|etag|request_?id|incomplete_results|success|ok)$/i

/** A lista principal de uma resposta como {"results": […], "has_more": false}. */
export function mainList(data: JsonRecord | Json[]): JsonRecord[] | undefined {
  const lists = Array.isArray(data) ? [data] : Object.values(data).filter(value => Array.isArray(value))
  const [list, ...others] = lists as Json[][]
  if (!list || others.length) return undefined
  // Só vira lista quando o resto do objeto é detalhe de paginação, não conteúdo.
  if (!Array.isArray(data) && Object.entries(data).some(([key, value]) => value !== list && !PAGING.test(key))) return undefined
  return list.every(isRecord) ? list as JsonRecord[] : undefined
}
