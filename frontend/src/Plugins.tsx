import { CalendarDays, CheckCircle2, FileSpreadsheet, FileText, FolderOpen, ListTodo, Mail, Plug, Presentation, X } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, errorMessage } from './api'
import type { Bot, GooglePluginStatus, GoogleProduct } from './api'

type GoogleService = {
  id: GoogleProduct
  name: string
  icon: LucideIcon
  detail: string
  mcp?: boolean
  ready: (status: GooglePluginStatus) => boolean
  reconnect: string
}

// Cada serviço Google é um plugin separado: a pessoa escolhe quais Zaibots usam qual.
const googleServices: GoogleService[] = [
  { id: 'gmail', name: 'Gmail', icon: Mail, ready: () => true, reconnect: '',
    detail: 'Lê e-mails recentes, cria rascunhos (nunca envia) e organiza mensagens.' },
  { id: 'agenda', name: 'Google Agenda', icon: CalendarDays, ready: () => true, reconnect: '',
    detail: 'Consulta os compromissos da semana e cria eventos, sem convidar ninguém.' },
  { id: 'drive', name: 'Google Drive', icon: FolderOpen, ready: status => status.drive_enabled,
    reconnect: 'Reconecte a conta para liberar o Drive.',
    detail: 'Busca e lê arquivos; edita ou cria arquivos de texto. Não compartilha nem apaga.' },
  { id: 'docs', name: 'Google Docs', icon: FileText, mcp: true, ready: status => status.drive_enabled,
    reconnect: 'Reconecte a conta para liberar o Docs.',
    detail: 'Lê documentos, troca trechos de texto e acrescenta texto no fim.' },
  { id: 'sheets', name: 'Google Sheets', icon: FileSpreadsheet, mcp: true, ready: status => status.drive_enabled,
    reconnect: 'Reconecte a conta para liberar o Sheets.',
    detail: 'Mostra as abas, lê e escreve intervalos e adiciona linhas em planilhas.' },
  { id: 'slides', name: 'Google Slides', icon: Presentation, mcp: true, ready: status => status.drive_enabled,
    reconnect: 'Reconecte a conta para liberar o Slides.',
    detail: 'Lê o texto de cada slide e troca trechos em toda a apresentação.' },
  { id: 'tasks', name: 'Google Tarefas', icon: ListTodo, mcp: true, ready: status => status.tasks_enabled,
    reconnect: 'Sua conexão é anterior ao Google Tarefas. Reconecte e aceite a nova permissão.',
    detail: 'Lista suas tarefas, cria novas e marca como concluídas.' },
]

const upcoming = [
  { name: 'HubSpot', type: 'CRM', detail: 'Contatos, negócios e tarefas' },
  { name: 'Salesforce', type: 'CRM', detail: 'Oportunidades e clientes' },
  { name: 'Pipedrive', type: 'CRM', detail: 'Funil de vendas' },
  { name: 'Notion', type: 'Workspace', detail: 'Páginas e bases de dados' },
]

function PluginDialog({ close, allowExternal }: { close: () => void; allowExternal: boolean }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [google, setGoogle] = useState<GooglePluginStatus | null>(null)
  const [bots, setBots] = useState<Bot[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')

  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    const controller = new AbortController()
    void Promise.all([api.googlePlugin(controller.signal), api.bots(controller.signal)])
      .then(([status, list]) => { if (!controller.signal.aborted) { setGoogle(status); setBots(list) } })
      .catch(err => { if (!controller.signal.aborted) setError(errorMessage(err)) })
    return () => { controller.abort(); element?.close() }
  }, [])

  async function connect() {
    setBusy('connect')
    setError('')
    try {
      const { url } = await api.connectGoogle()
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
      setGoogle({ configured: google?.configured ?? false, connected: false, drive_enabled: false, write_enabled: false, tasks_enabled: false, email: null, bot_ids: [], bot_products: {} })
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

  return <dialog ref={dialog} className="plugins-dialog" aria-labelledby="plugins-title" onCancel={close}>
    <header className="plugins-header">
      <div><h2 id="plugins-title">Plugins</h2><p>Conecte serviços à sua conta. Você escolhe quais Zaibots podem ler os dados.</p></div>
      <button className="icon-button" onClick={close} aria-label="Fechar plugins"><X size={20} /></button>
    </header>
    <div className="plugins-list">
      <section className="plugin-entry">
        <div className="plugin-entry-head"><span className="plugin-icon"><Plug size={20} /></span>
          <div><h3>Conta Google</h3><p>Um login para todos os serviços abaixo</p></div>
          {google?.connected
            ? <span className="plugin-connected"><CheckCircle2 size={15} /> Conectado</span>
            : google && <span className="status-pill soon">não conectado</span>}
        </div>
        <p>Conecte uma vez e escolha, em cada serviço, quais Zaibots podem usá-lo. Toda alteração pede sua aprovação antes de rodar; nada é compartilhado com terceiros nem enviado por e-mail.</p>
        {google?.connected ? <>
          <p className="plugin-account"><Mail size={15} /> {google.email}</p>
          {(!google.write_enabled || !google.tasks_enabled) && <button className="secondary" disabled={!allowExternal || !!busy || !google.configured}
            onClick={() => void connect()}>Reconectar para liberar tudo</button>}
          <button className="text-button" disabled={!!busy} onClick={() => void disconnect()}>Desconectar Google</button>
        </> : <button className="secondary" disabled={!allowExternal || !google?.configured || !!busy}
          onClick={() => void connect()}>{busy === 'connect' ? 'Conectando…' : 'Conectar Google'}</button>}
        {!allowExternal && <small>O administrador desativou integrações externas neste workspace.</small>}
        {google && !google.configured && <small>O administrador precisa configurar o OAuth do Google no servidor.</small>}
      </section>
      {googleServices.map(service => {
        const Icon = service.icon
        const ready = !!google?.connected && service.ready(google)
        const users = google ? bots.filter(bot => google.bot_products[bot.id]?.includes(service.id)) : []
        return <section key={service.id} className="plugin-entry">
          <div className="plugin-entry-head"><span className="plugin-icon"><Icon size={20} /></span>
            <div><h3>{service.name}</h3><p>{service.mcp ? 'MCP oficial do Google' : 'Google'} · {ready
              ? `${users.length} ${users.length === 1 ? 'Zaibot' : 'Zaibots'}` : 'usa a Conta Google'}</p></div>
            {ready
              ? <span className="plugin-connected"><CheckCircle2 size={15} /> Pronto</span>
              : google && <span className="status-pill soon">{google.connected ? 'reconectar' : 'não conectado'}</span>}
          </div>
          <p>{service.detail}</p>
          {google?.connected && !ready && <p className="plugin-help">{service.reconnect}</p>}
          {ready && <fieldset className="plugin-bots"><legend>Zaibots que podem usar o {service.name}</legend>
            {bots.length ? bots.map(bot => <label key={bot.id}><input type="checkbox"
              checked={!!google?.bot_products[bot.id]?.includes(service.id)} disabled={!!busy || !allowExternal}
              onChange={event => void toggle(bot, service.id, event.target.checked)} />{bot.name}</label>)
              : <p>Crie um Zaibot para usar o {service.name} no chat.</p>}
          </fieldset>}
        </section>
      })}
      {upcoming.map(item => <section key={item.name} className="plugin-entry upcoming">
        <div className="plugin-entry-head"><span className="plugin-icon"><Plug size={19} /></span>
          <div><h3>{item.name}</h3><p>{item.type} · {item.detail}</p></div>
          <span className="plugin-soon">Em breve</span></div>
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
