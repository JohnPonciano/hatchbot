import { CalendarDays, CheckCircle2, FileSpreadsheet, FileText, FolderOpen, ListTodo, Mail, Plug, Presentation, X } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, errorMessage } from './api'
import type { Bot, GooglePluginStatus, GoogleProduct } from './api'
import { Creature } from './Egg'

type GoogleService = {
  id: GoogleProduct
  name: string
  icon: LucideIcon
  /** Cor da marca do produto no tile (padrão de mercado dos catálogos de integração). */
  color: string
  /** Logo oficial do produto (Simple Icons, CC0) servido de /icons/plugins/. */
  logo: string
  detail: string
  mcp?: boolean
  ready: (status: GooglePluginStatus) => boolean
  reconnect: string
}

// Cada serviço Google é um plugin separado, com login OAuth próprio por serviço.
const googleServices: GoogleService[] = [
  { id: 'gmail', name: 'Gmail', icon: Mail, color: '#EA4335', logo: '/icons/plugins/gmail.svg', ready: status => status.products?.gmail ?? status.connected, reconnect: '',
    detail: 'Lê e-mails recentes, cria rascunhos (nunca envia) e organiza mensagens.' },
  { id: 'agenda', name: 'Google Agenda', icon: CalendarDays, color: '#4285F4', logo: '/icons/plugins/googlecalendar.svg', ready: status => status.products?.agenda ?? status.connected, reconnect: '',
    detail: 'Consulta os compromissos da semana e cria eventos, sem convidar ninguém.' },
  { id: 'drive', name: 'Google Drive', icon: FolderOpen, color: '#0F9D58', logo: '/icons/plugins/googledrive.svg', ready: status => status.products?.drive ?? status.drive_enabled,
    reconnect: 'Conecte o Drive para liberar.',
    detail: 'Busca e lê arquivos; edita ou cria arquivos de texto. Não compartilha nem apaga.' },
  { id: 'docs', name: 'Google Docs', icon: FileText, color: '#669DF6', logo: '/icons/plugins/googledocs.svg', mcp: true, ready: status => status.products?.docs ?? status.drive_enabled,
    reconnect: 'Conecte o Docs para liberar.',
    detail: 'Lê documentos, troca trechos de texto e acrescenta texto no fim.' },
  { id: 'sheets', name: 'Google Sheets', icon: FileSpreadsheet, color: '#34A853', logo: '/icons/plugins/googlesheets.svg', mcp: true, ready: status => status.products?.sheets ?? status.drive_enabled,
    reconnect: 'Conecte o Sheets para liberar.',
    detail: 'Mostra as abas, lê e escreve intervalos e adiciona linhas em planilhas.' },
  { id: 'slides', name: 'Google Slides', icon: Presentation, color: '#F9AB00', logo: '/icons/plugins/googleslides.svg', mcp: true, ready: status => status.products?.slides ?? status.drive_enabled,
    reconnect: 'Conecte o Slides para liberar.',
    detail: 'Lê o texto de cada slide e troca trechos em toda a apresentação.' },
  { id: 'tasks', name: 'Google Tarefas', icon: ListTodo, color: '#1A73E8', logo: '/icons/plugins/googletasks.svg', mcp: true, ready: status => status.products?.tasks ?? status.tasks_enabled,
    reconnect: 'Conecte o Tarefas e aceite a permissão dele.',
    detail: 'Lista suas tarefas, cria novas e marca como concluídas.' },
]

const upcoming = [
  { name: 'HubSpot', type: 'CRM', detail: 'Contatos, negócios e tarefas', color: '#FF7A59', logo: '/icons/plugins/hubspot.svg' },
  { name: 'Salesforce', type: 'CRM', detail: 'Oportunidades e clientes', color: '#00A1E0', logo: '' },
  { name: 'Pipedrive', type: 'CRM', detail: 'Funil de vendas', color: '#00B26B', logo: '' },
  { name: 'Notion', type: 'Workspace', detail: 'Páginas e bases de dados', color: '#111111', logo: '/icons/plugins/notion.svg' },
]

function PluginDialog({ close, allowExternal }: { close: () => void; allowExternal: boolean }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [google, setGoogle] = useState<GooglePluginStatus | null>(null)
  const [bots, setBots] = useState<Bot[]>([])
  const [selectedBotId, setSelectedBotId] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')

  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    const controller = new AbortController()
    void Promise.all([api.googlePlugin(controller.signal), api.bots(controller.signal)])
      .then(([status, list]) => {
        if (!controller.signal.aborted) {
          setGoogle(status)
          setBots(list)
          setSelectedBotId(current => current ?? list[0]?.id ?? null)
        }
      })
      .catch(err => { if (!controller.signal.aborted) setError(errorMessage(err)) })
    return () => { controller.abort(); element?.close() }
  }, [])

  async function connect(product?: GoogleProduct) {
    setBusy(product ? `connect:${product}` : 'connect')
    setError('')
    try {
      const { url } = await api.connectGoogle(product)
      window.location.assign(url)
    } catch (err) {
      setError(errorMessage(err))
      setBusy('')
    }
  }

  async function disconnect() {
    if (!window.confirm('Desconectar Google e remover o acesso dos Zaibots?')) return
    setBusy('disconnect')
    setError('')
    try {
      await api.disconnectGoogle()
      setGoogle({ configured: google?.configured ?? false, connected: false, drive_enabled: false, write_enabled: false, tasks_enabled: false, products: { gmail: false, agenda: false, drive: false, docs: false, sheets: false, slides: false, tasks: false }, email: null, bot_ids: [], bot_products: {} })
    } catch (err) { setError(errorMessage(err)) }
    finally { setBusy('') }
  }

  async function toggle(bot: Bot, product: GoogleProduct, enabled: boolean) {
    setBusy(`${product}:${bot.id}`)
    setError('')
    try {
      await api.googleBotAccess(bot.id, enabled, product)
      setGoogle(status => {
        if (!status) return status
        const current = status.bot_products[bot.id] ?? []
        const products = enabled ? [...new Set([...current, product])] : current.filter(item => item !== product)
        const bot_products = { ...status.bot_products, [bot.id]: products }
        if (!products.length) delete bot_products[bot.id]
        return { ...status, bot_products, bot_ids: Object.keys(bot_products) }
      })
    } catch (err) { setError(errorMessage(err)) }
    finally { setBusy('') }
  }

  const selectedBot = bots.find(bot => bot.id === selectedBotId) ?? bots[0]

  return <dialog ref={dialog} className="plugins-dialog" aria-labelledby="plugins-title" onCancel={close}>
    <header className="plugins-header">
      <div><h2 id="plugins-title">Plugins</h2><p>Escolha um Zaibot e ligue os plugins que ele pode usar. Alterações sempre pedem sua aprovação antes de rodar.</p></div>
      <button className="icon-button" onClick={close} aria-label="Fechar plugins"><X size={20} /></button>
    </header>
    <section className="plugin-account-strip">
      <span className="plugin-icon plugin-tile brand"><img src="/icons/plugins/google.svg" alt="" width={22} height={22} /></span>
      <div>
        <strong>Conta Google</strong>
        <p>{google?.connected
          ? `${google.email} · um login para todos os serviços`
          : 'Não conectada — conecte tudo de uma vez ou serviço por serviço abaixo.'}</p>
      </div>
      {google?.connected ? <>
        {(!google.write_enabled || !google.tasks_enabled) && <button className="secondary small" disabled={!allowExternal || !!busy || !google.configured}
          onClick={() => void connect()}>Reconectar tudo</button>}
        <button className="text-button" disabled={!!busy} onClick={() => void disconnect()}>Desconectar</button>
      </> : <button className="primary small" disabled={!allowExternal || !google?.configured || !!busy}
        onClick={() => void connect()}>{busy === 'connect' ? 'Conectando…' : 'Conectar Google'}</button>}
    </section>
    {!allowExternal && <p className="plugin-help">O administrador desativou integrações externas neste workspace.</p>}
    {google && !google.configured && <p className="plugin-help">O administrador precisa configurar o OAuth do Google no servidor.</p>}
    <div className="plugin-bot-picker" role="group" aria-label="Escolha o Zaibot">
      {bots.map(bot => <button key={bot.id} type="button"
        className={bot.id === selectedBot?.id ? 'bot-chip active' : 'bot-chip'}
        aria-pressed={bot.id === selectedBot?.id}
        onClick={() => setSelectedBotId(bot.id)}>
        <Creature shape={bot.shape} color={bot.color} size={20} />{bot.name}
      </button>)}
      {!bots.length && <p className="plugin-help">Crie um Zaibot para usar plugins no chat.</p>}
    </div>
    <div className="plugin-apps">
      {googleServices.map(service => {
        const ready = !!google?.connected && service.ready(google)
        const connecting = busy === `connect:${service.id}`
        const enabled = !!selectedBot && !!google?.bot_products[selectedBot.id]?.includes(service.id)
        return <section key={service.id} className="plugin-app">
          <div className="plugin-app-head"><span className="plugin-icon plugin-tile brand"><img src={service.logo} alt="" width={22} height={22} /></span>
            <div><h3>{service.name}</h3><p>{service.mcp ? 'MCP oficial do Google' : 'Google'}</p></div>
            {ready
              ? <span className="plugin-connected"><CheckCircle2 size={15} /> Pronto</span>
              : google && <span className="status-pill soon">não conectado</span>}
          </div>
          <p className="plugin-app-detail">{service.detail}</p>
          {ready ? <label className="plugin-switch-row">
            <span>{enabled ? `${selectedBot?.name} pode usar` : `Permitir no ${selectedBot?.name ?? 'Zaibot'}`}</span>
            <input type="checkbox" className="plugin-switch" aria-label={`Permitir ${service.name} para ${selectedBot?.name ?? ''}`}
              checked={enabled} disabled={!!busy || !allowExternal || !selectedBot}
              onChange={event => { if (selectedBot) void toggle(selectedBot, service.id, event.target.checked) }} />
          </label>
          : google && <div className="plugin-app-foot">
            <small className="plugin-help">{google.connected ? service.reconnect : `Login OAuth só do ${service.name.replace(/^Google /, '')}.`}</small>
            <button className="primary small" disabled={!allowExternal || !google.configured || !!busy}
              onClick={() => void connect(service.id)}>{connecting ? 'Conectando…' : 'Conectar'}</button>
          </div>}
        </section>
      })}
      {upcoming.map(item => <section key={item.name} className="plugin-app upcoming">
        <div className="plugin-app-head">{item.logo
          ? <span className="plugin-icon plugin-tile brand"><img src={item.logo} alt="" width={22} height={22} /></span>
          : <span className="plugin-icon plugin-tile" style={{ background: item.color }} aria-hidden="true">{item.name[0]}</span>}
          <div><h3>{item.name}</h3><p>{item.type}</p></div>
          <span className="plugin-soon">Em breve</span></div>
        <p className="plugin-app-detail">{item.detail}</p>
      </section>)}
    </div>
    {error && <p className="form-error" role="alert">{error}</p>}
  </dialog>
}

export function PluginsSection({ allowExternal }: { allowExternal: boolean }) {
  const [open, setOpen] = useState(false)
  return <section className="mcp-section">
    <header className="mcp-section-head"><div>
      <h2>Plugins</h2>
      <p className="page-intro">Agenda e e-mail pessoais, CRM e ferramentas de escritório em um só lugar.</p>
    </div><button className="secondary small" onClick={() => setOpen(true)}><Plug size={15} /> Abrir plugins</button></header>
    {open && <PluginDialog allowExternal={allowExternal} close={() => setOpen(false)} />}
  </section>
}
