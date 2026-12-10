import { Check, CheckCheck, Copy, FlaskConical, KeyRound, MessageSquare, Pause, Play, Plus, Radar, Siren, Trash2, X } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError, errorMessage } from './api'
import type { AlertPayload, Bot, Watch, WatchAlert, WatchInput, WatchProposal } from './api'

const when = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'short' })

const sourceLabels: Record<string, string> = {
  leads: 'Leads fora do CRM',
  campaign: 'Disparos que falharam',
  inbox: 'Endereço de entrada',
}

const intervals = [
  { minutes: 2, label: 'A cada 2 min' },
  { minutes: 5, label: 'A cada 5 min' },
  { minutes: 15, label: 'A cada 15 min' },
  { minutes: 60, label: 'A cada hora' },
]

export function every(minutes: number) {
  if (minutes % 1440 === 0) return 'todo dia'
  if (minutes % 60 === 0) return minutes === 60 ? 'a cada hora' : `a cada ${minutes / 60} horas`
  return minutes === 1 ? 'a cada minuto' : `a cada ${minutes} minutos`
}

/** O bot propõe ficar de olho em algo. Só começa depois do OK. */
export function WatchProposalCard({ proposal, text, onConfirm, onCancel }: {
  proposal: WatchProposal; text: string;
  onConfirm: () => Promise<void>; onCancel: () => Promise<void>;
}) {
  const [busy, setBusy] = useState<'confirm' | 'cancel' | null>(null)

  async function act(kind: 'confirm' | 'cancel') {
    setBusy(kind)
    try {
      await (kind === 'confirm' ? onConfirm() : onCancel())
    } finally {
      setBusy(null)
    }
  }

  return <div className={`card watch-card ${proposal.status}`}>
    <div className="card-heading"><Radar size={16} /><strong>Ficar de olho</strong>
      <span className="card-tag">{proposal.label}</span></div>
    <p className="card-summary">{text}</p>
    <dl className="watch-terms">
      <div><dt>O quê</dt><dd>{proposal.what}</dd></div>
      <div><dt>Me chama quando</dt><dd>{proposal.urgent_when || 'algo parecer urgente'}</dd></div>
      <div><dt>Frequência</dt><dd>{every(proposal.interval_minutes)}, mesmo com o app fechado</dd></div>
    </dl>
    {proposal.status === 'proposed' ? <div className="card-actions">
      <button className="primary small" disabled={!!busy} onClick={() => void act('confirm')}><Check size={15} /> {busy === 'confirm' ? 'Ligando…' : 'Ligar vigia'}</button>
      <button className="secondary small" disabled={!!busy} onClick={() => void act('cancel')}>{busy === 'cancel' ? 'Cancelando…' : 'Agora não'}</button>
    </div> : <p className={`decision ${proposal.status === 'active' ? 'approved' : 'rejected'}`}>
      {proposal.status === 'active' ? <><Check size={14} /> Vigia ligado</> : <><X size={14} /> Cancelado</>}
    </p>}
    <small className="routine-note">Eu nunca respondo nem envio nada sozinho: quando for urgente, te chamo com um rascunho para você conferir.</small>
  </div>
}

function CopyButton({ text, label = 'Copiar rascunho' }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false)
  return <button className="secondary small" onClick={() => {
    void navigator.clipboard?.writeText(text).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), 1800)
    })
  }}>{copied ? <><Check size={14} /> Copiado</> : <><Copy size={14} /> {label}</>}</button>
}

/** O vigia achou algo urgente: o que aconteceu, por que importa e o rascunho. */
export function AlertCard({ alert, botName, onDecide }: {
  alert: AlertPayload; botName: string;
  onDecide: (status: 'resolved' | 'dismissed' | 'urgent') => Promise<void>;
}) {
  const [busy, setBusy] = useState(false)
  const open = alert.status === 'urgent'

  async function decide(status: 'resolved' | 'dismissed' | 'urgent') {
    setBusy(true)
    try {
      await onDecide(status)
    } finally {
      setBusy(false)
    }
  }

  return <div className={`card alert-card ${alert.status}`} role={open ? 'alert' : undefined}>
    <div className="card-heading">
      <Siren size={16} className={open ? 'alert-icon' : ''} />
      <strong>{open ? 'Urgente' : alert.status === 'resolved' ? 'Resolvido' : alert.status === 'dismissed' ? 'Não era urgente' : 'Alerta'}</strong>
      <span className="card-tag">{alert.what}</span>
    </div>
    {(alert.subject || alert.sender) && <p className="alert-origin">
      {alert.subject && <strong>{alert.subject}</strong>}
      <small>{alert.sender && <>{alert.sender} · </>}{when.format(new Date(alert.received_at))}</small>
    </p>}
    <p className="alert-summary">{alert.summary}</p>
    {alert.why && <p className="alert-why"><strong>Por que agora:</strong> {alert.why}</p>}
    {alert.draft && <div className="alert-draft">
      <span>Rascunho de {botName} para você conferir e enviar</span>
      <p>{alert.draft}</p>
    </div>}
    {alert.no_credits && <small className="routine-note">Sem créditos para escrever o rascunho agora. A triagem continuou funcionando.</small>}
    {open ? <div className="card-actions">
      {alert.draft && <CopyButton text={alert.draft} />}
      <button className="primary small" disabled={busy} onClick={() => void decide('resolved')}><CheckCheck size={15} /> Já resolvi</button>
      <button className="text-button small" disabled={busy} onClick={() => void decide('dismissed')}>Não era urgente</button>
    </div> : alert.status !== 'removed' && <div className="card-actions">
      {alert.draft && <CopyButton text={alert.draft} />}
      <button className="text-button small" disabled={busy} onClick={() => void decide('urgent')}>Reabrir</button>
    </div>}
  </div>
}

function WatchRow({ watch, run, openBot }: {
  watch: Watch;
  run: (work: () => Promise<unknown>, done: string) => Promise<void>;
  openBot: (id: string) => void;
}) {
  const [urgent, setUrgent] = useState(watch.urgent_when)
  const [key, setKey] = useState<{ key: string; url: string } | null>(null)

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run(() => api.updateWatch(watch.id, { urgent_when: urgent.trim() }), 'Critério de urgência salvo.')
  }

  const hookUrl = key ? new URL(key.url, location.origin).href : ''
  const curl = key ? `curl -X POST "${hookUrl}" -H "X-Watch-Key: ${key.key}" -H "Content-Type: application/json" -d '{"from":"Sistema","subject":"Pedido parado","text":"O pedido 123 está parado."}'` : ''

  return <li className={`watch-item ${watch.active ? '' : 'paused'}`}>
    <div className="watch-item-head">
      <div>
        <strong>{watch.what}</strong>
        <small>
          <button className="link-button" onClick={() => openBot(watch.bot_id ?? 'principal')}>{watch.bot_name}</button>
          {' · '}{sourceLabels[watch.source] ?? watch.source}{' · '}{every(watch.interval_minutes)}
          {watch.last_run_at && <> · olhou {when.format(new Date(watch.last_run_at))}</>}
        </small>
      </div>
      <div className="watch-item-state">
        {watch.open_alerts > 0 && <span className="pill warn"><Siren size={12} /> {watch.open_alerts} urgente{watch.open_alerts === 1 ? '' : 's'}</span>}
        <span className={`pill ${watch.active ? 'ok' : ''}`}>{watch.active ? (watch.held ? 'Esperando' : 'De olho') : 'Pausado'}</span>
      </div>
    </div>
    {watch.last_error && <p className="feedback small" role="status">{watch.last_error}</p>}
    <form className="watch-form" onSubmit={save}>
      <label>Me chama quando
        <input value={urgent} maxLength={600} placeholder="Ex.: cliente reclamar, pedido parado, prazo vencendo hoje" onChange={event => setUrgent(event.target.value)} />
      </label>
      <label>Frequência
        <select value={watch.interval_minutes} onChange={event => void run(() => api.updateWatch(watch.id, { interval_minutes: Number(event.target.value) }), 'Frequência atualizada.')}>
          {[...intervals, ...(intervals.some(option => option.minutes === watch.interval_minutes) ? [] : [{ minutes: watch.interval_minutes, label: every(watch.interval_minutes) }])]
            .map(option => <option key={option.minutes} value={option.minutes}>{option.label}</option>)}
        </select>
      </label>
      <button className="secondary small" disabled={urgent.trim() === watch.urgent_when}>Salvar</button>
    </form>
    {watch.source === 'inbox' && <div className="watch-hook">
      <p><strong>Endereço de entrada.</strong> Qualquer sistema (loja, ERP, Zapier, Make) manda avisos para este endereço e o vigia analisa cada um. Quando o e-mail nativo chegar, ele entra por aqui também.</p>
      {key ? <>
        <code className="watch-code">{curl}</code>
        <div className="card-actions">
          <CopyButton text={curl} label="Copiar exemplo" />
          <CopyButton text={key.key} label="Copiar chave" />
        </div>
        <small className="routine-note">A chave aparece só agora. Gerar outra derruba a anterior.</small>
      </> : <button className="secondary small" onClick={() => void run(async () => setKey(await api.watchKey(watch.id)), 'Chave nova gerada. Guarde agora: ela não aparece de novo.')}>
        <KeyRound size={14} /> {watch.has_key ? 'Gerar chave nova' : 'Gerar chave'}
      </button>}
    </div>}
    <div className="card-actions">
      <button className="secondary small" onClick={() => void run(() => api.updateWatch(watch.id, { active: !watch.active }), watch.active ? 'Vigia pausado.' : 'Vigia ligado de novo.')}>
        {watch.active ? <><Pause size={14} /> Pausar</> : <><Play size={14} /> Ligar</>}
      </button>
      {watch.active && <button className="secondary small" onClick={() => void run(() => api.testWatch(watch.id), 'Mandei um aviso de teste. Em alguns segundos o alerta aparece no chat do bot e no celular.')}>
        <FlaskConical size={14} /> Testar alerta
      </button>}
      <button className="text-button small danger-text" onClick={() => {
        if (confirm(`Desligar e apagar o vigia “${watch.what}”?`)) void run(() => api.deleteWatch(watch.id), 'Vigia apagado.')
      }}><Trash2 size={14} /> Apagar</button>
    </div>
  </li>
}

const sourceHints: Record<WatchInput['source'], string> = {
  leads: 'Leads dos formulários que não chegaram ao CRM.',
  campaign: 'E-mails da campanha que voltaram ou falharam.',
  inbox: 'Avisos que um sistema seu (loja, ERP, Zapier, Make) manda para o endereço de entrada do bot.',
}

/** Criar um vigia direto aqui, sem passar pelo chat. */
function WatchForm({ bots, onCreate }: { bots: Bot[]; onCreate: (input: WatchInput) => Promise<void> }) {
  const [open, setOpen] = useState(false)
  const [botId, setBotId] = useState('')
  const [source, setSource] = useState<WatchInput['source']>('inbox')
  const [what, setWhat] = useState('')
  const [urgent, setUrgent] = useState('')
  const [minutes, setMinutes] = useState(5)
  const [saving, setSaving] = useState(false)
  const chosen = botId || bots[0]?.id || ''

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!chosen || !what.trim()) return
    setSaving(true)
    try {
      await onCreate({ bot_id: chosen, source, what: what.trim(), urgent_when: urgent.trim(), interval_minutes: minutes })
      setWhat('')
      setUrgent('')
      setOpen(false)
    } catch {
      // O erro já aparece no topo da página.
    } finally {
      setSaving(false)
    }
  }

  if (bots.length === 0) return null
  if (!open) return <button className="secondary small new-routine" onClick={() => setOpen(true)}><Plus size={14} /> Novo vigia</button>
  return <form className="routine-form" onSubmit={event => void submit(event)}>
    <label>Bot
      <select value={chosen} onChange={event => setBotId(event.target.value)}>
        {bots.map(bot => <option key={bot.id} value={bot.id}>{bot.name}</option>)}
      </select>
    </label>
    <label>Fonte
      <select value={source} onChange={event => setSource(event.target.value as WatchInput['source'])}>
        {(Object.keys(sourceHints) as WatchInput['source'][]).map(name => <option key={name} value={name}>{sourceLabels[name]}</option>)}
      </select>
    </label>
    <small className="routine-note wide">{sourceHints[source]}</small>
    <label className="wide">O que vigiar
      <input value={what} maxLength={300} required placeholder="Ex.: Pedidos parados na loja" onChange={event => setWhat(event.target.value)} />
    </label>
    <label className="wide">Me chama quando
      <input value={urgent} maxLength={600} placeholder="Ex.: cliente reclamar, pedido parado, prazo vencendo hoje" onChange={event => setUrgent(event.target.value)} />
    </label>
    <label>Frequência
      <select value={minutes} onChange={event => setMinutes(Number(event.target.value))}>
        {intervals.map(option => <option key={option.minutes} value={option.minutes}>{option.label}</option>)}
      </select>
    </label>
    <div className="card-actions wide">
      <button className="primary small" disabled={saving || !what.trim()}><Check size={14} /> {saving ? 'Ligando…' : 'Ligar vigia'}</button>
      <button type="button" className="secondary small" disabled={saving} onClick={() => setOpen(false)}>Cancelar</button>
    </div>
    <small className="routine-note wide">Notícias, preços e sites não são fontes de vigia: para isso, crie uma rotina em Tarefas ou peça ao bot no chat.</small>
  </form>
}

export function WatchesView({ bots, onExpired, openBot, onChange }: {
  bots: Bot[]; onExpired: () => void; openBot: (id: string) => void; onChange: (openAlerts: number) => void;
}) {
  const [data, setData] = useState<{ watches: Watch[]; alerts: WatchAlert[] } | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [version, setVersion] = useState(0)

  const fail = useCallback((failure: unknown) => {
    if (failure instanceof ApiError && failure.status === 401) onExpired()
    else setError(errorMessage(failure))
  }, [onExpired])

  useEffect(() => {
    const controller = new AbortController()
    const load = () => api.watches(controller.signal).then(next => {
      setData(next)
      onChange(next.alerts.length)
    }).catch(failure => { if (!controller.signal.aborted) fail(failure) })
    void load()
    // O worker trabalha sozinho: a página acompanha o que ele encontra.
    const timer = setInterval(() => void load(), 15000)
    return () => {
      controller.abort()
      clearInterval(timer)
    }
  }, [version, fail, onChange])

  const run = useCallback(async (work: () => Promise<unknown>, done: string) => {
    setError('')
    setNotice('')
    try {
      await work()
      setNotice(done)
      setVersion(value => value + 1)
    } catch (failure) {
      fail(failure)
    }
  }, [fail])

  return <section className="list-page watches-page">
    <h1>Vigias</h1>
    <p className="page-intro">Os bots ficam de olho nessas fontes o tempo todo, mesmo com o app fechado. Quando algo é urgente, eles te chamam no chat e no celular com o que aconteceu e um rascunho de resposta. O resto vai no resumo do fim do dia.</p>
    {error && <div className="feedback" role="alert">{error}</div>}
    {notice && <p className="integration-success" role="status">{notice}</p>}
    {!data ? <p className="loading" role="status">Carregando vigias…</p> : <>
      {data.alerts.length > 0 && <>
        <h2 className="watch-section"><Siren size={16} /> Precisa de você</h2>
        <ul className="item-list watch-alerts">{data.alerts.map(alert => <li key={alert.id} className="list-item watch-alert">
          <div>
            <strong>{alert.subject || alert.summary}</strong>
            <small>{alert.bot_name} · {alert.what} · {when.format(new Date(alert.received_at))}</small>
            <p>{alert.summary}</p>
          </div>
          <div className="card-actions">
            <button className="secondary small" onClick={() => openBot(alert.bot_id ?? 'principal')}><MessageSquare size={14} /> Abrir</button>
            {alert.draft && <CopyButton text={alert.draft} />}
            <button className="primary small" onClick={() => void run(() => api.decideAlert(alert.id, 'resolved'), 'Alerta resolvido.')}><CheckCheck size={14} /> Já resolvi</button>
          </div>
        </li>)}</ul>
      </>}
      <h2 className="watch-section"><Radar size={16} /> De olho</h2>
      <WatchForm bots={bots} onCreate={async input => {
        setError('')
        setNotice('')
        try {
          await api.createWatch(input)
          setNotice(input.source === 'inbox'
            ? 'Vigia ligado. Gere a chave no vigia abaixo para o seu sistema mandar os avisos.'
            : 'Vigia ligado.')
          setVersion(value => value + 1)
        } catch (failure) {
          fail(failure)
          throw failure
        }
      }} />
      {data.watches.length === 0
        ? <div className="usage-empty watch-empty">
          <p>Nenhum vigia ainda. Crie um aqui ou abra um bot e peça, por exemplo:</p>
          <p><em>“Fica de olho nos leads do CRM e me chama se aparecer pedido de demonstração.”</em></p>
          <p>O bot propõe o vigia e ele começa depois do seu OK.</p>
        </div>
        : <ul className="watch-list">{data.watches.map(watch =>
          <WatchRow key={`${watch.id}-${watch.urgent_when}-${watch.interval_minutes}-${watch.active}`} watch={watch} run={run} openBot={openBot} />)}</ul>}
    </>}
  </section>
}
