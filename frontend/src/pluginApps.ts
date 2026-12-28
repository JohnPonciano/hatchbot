/** Catálogo de ferramentas: os serviços do Google e os que conectam por MCP, numa lista só. */
import { api, request } from './api'
import type { Bot, GooglePluginStatus, GoogleProduct, McpServer } from './api'

export interface PluginApp {
  id: string
  name: string
  category: Category
  detail: string
  login: 'auto' | 'setup' | 'token'
  /** Falso quando falta o administrador cadastrar o ZaiZai no serviço. */
  ready: boolean
  token_help: string
  server: McpServer | null
}

export type Category = 'agenda' | 'docs' | 'projetos' | 'vendas' | 'criacao' | 'dev'

export const categories: [Category, string][] = [
  ['agenda', 'E-mail e agenda'], ['docs', 'Documentos'], ['projetos', 'Tarefas e equipe'],
  ['vendas', 'Vendas e pagamentos'], ['criacao', 'Design e sites'], ['dev', 'Desenvolvimento'],
]

export interface Tool extends Omit<PluginApp, 'server'> {
  google?: GoogleProduct
  logo?: string
  color?: string
  connected: boolean
  account?: string
  error?: string | null
  /** Ainda sem conexão pronta: o que dá para fazer enquanto isso. */
  soon?: string
  bots: string[]
  actions: string[]
}

const googleTools: { id: GoogleProduct; name: string; category: Category; logo: string; detail: string }[] = [
  { id: 'gmail', name: 'Gmail', category: 'agenda', logo: 'gmail', detail: 'Busca e lê e-mails, cria rascunhos (nunca envia) e organiza mensagens.' },
  { id: 'agenda', name: 'Google Agenda', category: 'agenda', logo: 'googlecalendar', detail: 'Consulta seus compromissos e cria eventos na sua agenda. O cliente não recebe convite: o bot escreve a confirmação para você mandar.' },
  { id: 'drive', name: 'Google Drive', category: 'docs', logo: 'googledrive', detail: 'Busca e lê arquivos, cria e edita textos. Não compartilha nem apaga.' },
  { id: 'docs', name: 'Google Docs', category: 'docs', logo: 'googledocs', detail: 'Lê documentos, troca trechos e acrescenta texto no fim.' },
  { id: 'sheets', name: 'Google Sheets', category: 'docs', logo: 'googlesheets', detail: 'Lê e escreve intervalos e adiciona linhas em planilhas.' },
  { id: 'slides', name: 'Google Slides', category: 'docs', logo: 'googleslides', detail: 'Lê o texto dos slides e troca trechos na apresentação.' },
  { id: 'tasks', name: 'Google Tarefas', category: 'projetos', logo: 'googletasks', detail: 'Lista suas tarefas, cria novas e marca como concluídas.' },
]

const logos = new Set(['notion', 'linear', 'asana', 'jira', 'clickup', 'airtable', 'todoist', 'calendly', 'intercom', 'stripe', 'miro',
  'webflow', 'sentry', 'supabase', 'zoom', 'github', 'hubspot', 'mercadopago', 'paypal', 'wix',
  'trello', 'zapier', 'make', 'brevo', 'typeform'])
// Sem logo de uso livre: letra na cor da marca.
const colors: Record<string, string> = { canva: '#7d2ae8', calcom: '#3f3f46', slack: '#611f69', monday: '#d83a52', attio: '#2f6bff', granola: '#5d7a2f', fireflies: '#6a3df0',
  fathom: '#0f766e', otter: '#1d6fe0', readai: '#4c43d8', tldv: '#4b5563', jotform: '#c2570c', pipedrive: '#15803d', omie: '#0b7285', klaviyo: '#8a4b3a', metricool: '#a21caf', gamma: '#7c3aed' }

const waiting = 'Ainda não dá para conectar por aqui. Enquanto isso, conte ao bot como você cobra em Empresa, Fichas da empresa, e ele responde sobre preço e forma de pagamento. A cobrança você continua gerando no painel do serviço.'
/** Pedidos com frequência e ainda sem conexão: aparecem na busca com o que dá para fazer hoje. */
const soonTools: Tool[] = [
  { id: 'asaas', name: 'Asaas', color: '#0b5cd6', detail: 'Cobranças por Pix, boleto e cartão.' },
  { id: 'pagarme', name: 'Pagar.me', color: '#3f7d20', detail: 'Pagamentos por Pix, boleto e cartão.' },
].map(item => ({ ...item, category: 'vendas', login: 'setup', ready: false, soon: waiting, token_help: '', connected: false, bots: [], actions: [] }))

export function toolsOf(google: GooglePluginStatus, apps: PluginApp[]): Tool[] {
  return [
    ...googleTools.map((item): Tool => ({
      ...item, id: `google-${item.id}`, google: item.id, logo: `/icons/plugins/${item.logo}.svg`, login: 'auto', ready: google.configured, token_help: '',
      connected: google.connected && !!google.products?.[item.id], account: google.email ?? undefined, actions: [],
      bots: Object.entries(google.bot_products).filter(([, products]) => products.includes(item.id)).map(([bot]) => bot),
    })),
    ...apps.map(({ server, ...app }): Tool => ({
      ...app, logo: logos.has(app.id) ? `/icons/plugins/${app.id}.svg` : undefined, color: colors[app.id],
      connected: !!server, error: server?.last_error, bots: server?.bot_ids ?? [], actions: server?.tools.map(tool => tool.name) ?? [],
    })),
    ...soonTools,
  ]
}

export async function loadTools(signal?: AbortSignal): Promise<{ tools: Tool[]; bots: Bot[] }> {
  const [google, apps, bots] = await Promise.all([
    api.googlePlugin(signal), request<PluginApp[]>('/plugins/apps', { signal }), api.bots(signal),
  ])
  return { tools: toolsOf(google, apps), bots }
}

export async function loginUrl(service: GoogleProduct | `app:${string}`, approvalId?: string) {
  const { url } = service.startsWith('app:')
    ? await request<{ url: string }>(`/plugins/apps/${service.slice(4)}/connect`, { method: 'POST', body: { approval_id: approvalId } })
    : await api.connectGoogle(service as GoogleProduct, approvalId)
  return url
}

const LAST = 'dot-connecting'

/** Abre o login do serviço. Na volta, a tela sabe qual ferramenta mostrar. */
export async function openLogin(tool: Tool) {
  const url = await loginUrl(tool.google ?? `app:${tool.id}`)
  try { sessionStorage.setItem(LAST, tool.id) } catch { /* só perde o atalho da volta */ }
  window.location.assign(url)
}

export function returnedTool() {
  try {
    const id = new URLSearchParams(location.search).get('app') ?? sessionStorage.getItem(LAST)
    sessionStorage.removeItem(LAST)
    return id
  } catch {
    return null
  }
}

export const saveToken = (tool: Tool, token: string) => request<void>(`/plugins/apps/${tool.id}/token`, { method: 'POST', body: { token } })

export const setBot = (tool: Tool, bot: string, enabled: boolean) => tool.google
  ? api.googleBotAccess(bot, enabled, tool.google)
  : request<void>(`/plugins/apps/${tool.id}/bots/${bot}`, { method: 'POST', body: { enabled } })

export const disconnect = (tool: Tool) => tool.google ? api.disconnectGoogle() : request<void>(`/plugins/apps/${tool.id}`, { method: 'DELETE' })
