import { Check, Copy, Download, MonitorSmartphone, Plus, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, errorMessage } from './api'
import type { DesktopMachine } from './api'

const DESKTOP_DOWNLOAD = 'https://github.com/JohnPonciano/zaizai-desktop/releases'

interface DesktopRelease {
  version: string | null
  windows_url: string
  linux_url: string
  page_url: string
}

function when(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleString('pt-BR')
}

/** Computadores pareados com o app desktop: os bots navegam no Chrome/Edge deles. */
export function DesktopMachinesSection() {
  const [machines, setMachines] = useState<DesktopMachine[]>([])
  const [release, setRelease] = useState<DesktopRelease | null>(null)
  const [activity, setActivity] = useState<Array<{
    id: number; tool: string; target: string; result_summary: string; bot_name: string | null; created_at: string
  }>>([])
  const [name, setName] = useState('')
  const [token, setToken] = useState('')
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function load(signal?: AbortSignal) {
    try {
      setMachines(await api.desktopMachines(signal))
    } catch (failure) {
      if (!signal?.aborted) setError(errorMessage(failure))
    }
  }

  useEffect(() => {
    const controller = new AbortController()
    api.desktopMachines(controller.signal)
      .then(setMachines)
      .catch(failure => { if (!controller.signal.aborted) setError(errorMessage(failure)) })
    api.desktopLatestRelease(controller.signal)
      .then(setRelease)
      .catch(() => undefined) // sem a versão, o link genérico de downloads serve
    api.desktopActivity(controller.signal)
      .then(setActivity)
      .catch(() => undefined)
    const timer = window.setInterval(() => { void load() }, 20_000)
    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [])

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setCopied(false)
    try {
      const created = await api.createDesktopMachine({
        name: name.trim() || 'Meu computador',
        platform: navigator.platform || '',
        app_version: '',
      })
      setToken(created.token)
      setName('')
      await load()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  async function revoke(machine: DesktopMachine) {
    if (!window.confirm(`Revogar "${machine.name}"? O aplicativo para de conectar na hora.`)) return
    setError('')
    try {
      await api.deleteDesktopMachine(machine.id)
      await load()
    } catch (failure) {
      setError(errorMessage(failure))
    }
  }

  return <section className="desktop-section">
    <div className="card-heading"><MonitorSmartphone size={17} /> App desktop — navegador neste computador</div>
    <p className="card-summary">
      Instale o ZaiZai no seu Windows ou Linux: enquanto ele estiver aberto e conectado,
      o navegador dos seus bots abre no Chrome ou Edge <strong>deste computador</strong> (perfil
      separado por bot, sem mexer no seu perfil pessoal) — útil para sites que bloqueiam
      servidores. Fora isso, tudo continua igual.
    </p>
    <p className="card-summary">
      {release
        ? <><Download size={14} /> Baixar para{' '}
          <a href={release.windows_url} target="_blank" rel="noreferrer">Windows</a> ·{' '}
          <a href={release.linux_url} target="_blank" rel="noreferrer">Linux</a>
          {release.version ? <> (versão {release.version})</> : null} ·{' '}
          <a href={release.page_url} target="_blank" rel="noreferrer">todas as versões</a></>
        : <a href={DESKTOP_DOWNLOAD} target="_blank" rel="noreferrer">
          <Download size={14} /> Baixar o app ZaiZai para Windows/Linux
        </a>}
    </p>
    <p className="card-summary">
      Se o Windows mostrar um aviso de segurança ao abrir o instalador, toque em
      “Mais informações” → “Executar assim mesmo”. O app se atualiza sozinho depois de instalado.
    </p>
    {error && <p className="feedback" role="alert">{error}</p>}
    <form className="desktop-create" onSubmit={event => { void create(event) }}>
      <label>Nome deste computador
        <input value={name} maxLength={80} disabled={busy} onChange={event => setName(event.target.value)}
          placeholder="Ex.: Notebook do escritório" />
      </label>
      <button className="primary small" disabled={busy}>
        <Plus size={15} /> {busy ? 'Gerando…' : 'Gerar código de pareamento'}
      </button>
    </form>
    {token && <div className="desktop-token" role="status">
      <p>Cole este código no app desktop para parear. Ele aparece <strong>só agora</strong> —
        se fechar esta tela, gere outro e revogue este.</p>
      <code>{token}</code>
      <button className="secondary small" type="button" onClick={() => {
        void navigator.clipboard?.writeText(token)
        setCopied(true)
      }}>{copied ? <><Check size={14} /> Copiado</> : <><Copy size={14} /> Copiar</>}</button>
    </div>}
    {machines.length > 0 && <ul className="desktop-list">
      {machines.map(machine => <li key={machine.id}>
        <span className={machine.online ? 'card-tag' : 'card-tag'}>{machine.online ? 'conectado' : 'offline'}</span>
        <strong>{machine.name}</strong>
        <small>{machine.platform}{machine.app_version ? ` · v${machine.app_version}` : ''} ·
          visto por último {when(machine.last_seen_at)}
          {machine.web_session ? ' · janela do app logada' : ''}</small>
        <button className="text-button danger-text" type="button" onClick={() => { void revoke(machine) }}>
          <Trash2 size={14} /> Revogar
        </button>
      </li>)}
    </ul>}
    {activity.length > 0 && <>
      <div className="card-heading">Atividade no computador (30 dias)</div>
      <ul className="desktop-list">
        {activity.map(entry => <li key={entry.id}>
          <strong>{entry.bot_name ?? 'Zaibot'}</strong>
          <span>{entry.tool}{entry.target ? ` · ${entry.target}` : ''}</span>
          <small>{entry.result_summary} · {when(entry.created_at)}</small>
        </li>)}
      </ul>
      <p className="card-summary">Guardamos só o que foi feito (ferramenta e alvo), nunca o conteúdo dos arquivos ou das páginas.</p>
    </>}
  </section>
}
