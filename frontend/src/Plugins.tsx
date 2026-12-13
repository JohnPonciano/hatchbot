import { CalendarDays, CheckCircle2, FolderOpen, Mail, Plug, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, errorMessage } from './api'
import type { Bot, GooglePluginStatus } from './api'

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
      setGoogle({ configured: google?.configured ?? false, connected: false, drive_enabled: false, email: null, bot_ids: [] })
    } catch (err) { setError(errorMessage(err)) }
    finally { setBusy('') }
  }

  async function toggle(bot: Bot, enabled: boolean) {
    setBusy(bot.id)
    setError('')
    try {
      await api.googleBotAccess(bot.id, enabled)
      setGoogle(status => status && ({ ...status, bot_ids: enabled
        ? [...status.bot_ids, bot.id] : status.bot_ids.filter(id => id !== bot.id) }))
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
        <div className="plugin-entry-head"><span className="plugin-icon"><CalendarDays size={20} /></span>
          <div><h3>Google</h3><p>Agenda, Gmail e Drive · somente leitura</p></div>
          {google?.connected && <span className="plugin-connected"><CheckCircle2 size={15} /> Conectado</span>}
        </div>
        <p>Consulte compromissos dos próximos 7 dias, resumos de e-mails recentes e busque ou leia arquivos do Drive. <FolderOpen size={14} aria-hidden="true" /> O Drive dá acesso de leitura a arquivos da conta e compartilhados com ela. Nenhum arquivo é criado, editado ou apagado.</p>
        {google?.connected ? <>
          <p className="plugin-account"><Mail size={15} /> {google.email}</p>
          {!google.drive_enabled && <p className="plugin-help">Sua conexão é anterior ao suporte a Drive. Reconecte e aceite a nova permissão para habilitar a leitura.</p>}
          <fieldset className="plugin-bots"><legend>Permitir leitura para estes Zaibots</legend>
            {bots.length ? bots.map(bot => <label key={bot.id}><input type="checkbox"
              checked={google.bot_ids.includes(bot.id)} disabled={!!busy || !allowExternal}
              onChange={event => void toggle(bot, event.target.checked)} />{bot.name}</label>)
              : <p>Crie um Zaibot para usar o Google no chat.</p>}
          </fieldset>
          {!google.drive_enabled && <button className="secondary" disabled={!allowExternal || !!busy || !google.configured}
            onClick={() => void connect()}>Reconectar para habilitar Drive</button>}
          <button className="text-button" disabled={!!busy} onClick={() => void disconnect()}>Desconectar Google</button>
        </> : <button className="secondary" disabled={!allowExternal || !google?.configured || !!busy}
          onClick={() => void connect()}>{busy === 'connect' ? 'Conectando…' : 'Conectar Google'}</button>}
        {!allowExternal && <small>O administrador desativou integrações externas neste workspace.</small>}
        {google && !google.configured && <small>O administrador precisa configurar o OAuth do Google no servidor.</small>}
      </section>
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
