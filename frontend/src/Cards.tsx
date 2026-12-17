import { useState } from 'react'
import { Check, CircleCheck, ClipboardList, Repeat, TriangleAlert, X } from 'lucide-react'
import type { ApprovalPayload, ApprovalStatus, ResultPayload, ShowCardPayload } from './api'

const timeFormat = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'short' })
export const intervals = [
  { minutes: 60, label: 'A cada hora' },
  { minutes: 1440, label: 'Todo dia' },
  { minutes: 10080, label: 'Toda semana' },
  { minutes: 2, label: 'A cada 2 min (demo)' },
]

const numberFmt = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 2 })

function formatValue(value: number, unit?: string) {
  const text = numberFmt.format(value)
  if (!unit) return text
  return ['R$', 'US$', '€', '$'].includes(unit) ? `${unit} ${text}` : `${text} ${unit}`
}

/** Cartão generativo do bot: gráfico de barras, tabela ou indicadores (dados já validados no servidor). */
export function ShowCardView({ payload }: { payload: ShowCardPayload }) {
  const card = payload.card
  const title = card.title || 'Cartão'
  if (card.type === 'chart' && card.labels?.length && card.values?.length) {
    const max = Math.max(...card.values.map(value => Math.abs(value)), 1)
    return <div className="card show-card">
      <div className="card-heading"><strong>{title}</strong></div>
      <div className="show-chart" role="img" aria-label={`Gráfico ${title}`}>
        {card.values.map((value, index) => <div key={index} className="show-bar-col">
          <span className="show-bar-value">{formatValue(value, card.unit)}</span>
          <div className="show-bar" style={{ height: `${Math.max(4, Math.abs(value) / max * 100)}%` }} />
          <span className="show-bar-label">{card.labels?.[index] ?? ''}</span>
        </div>)}
      </div>
    </div>
  }
  if (card.type === 'table' && card.columns?.length && card.rows?.length) {
    return <div className="card show-card">
      <div className="card-heading"><strong>{title}</strong></div>
      <div className="show-table-wrap"><table className="show-table">
        <thead><tr>{card.columns.map((column, index) => <th key={index}>{column}</th>)}</tr></thead>
        <tbody>{card.rows.map((row, rowIndex) => <tr key={rowIndex}>
          {row.map((cell, cellIndex) => <td key={cellIndex}>{cell}</td>)}
        </tr>)}</tbody>
      </table></div>
    </div>
  }
  if (card.type === 'kpis' && card.items?.length) {
    return <div className="card show-card">
      <div className="card-heading"><strong>{title}</strong></div>
      <div className="show-kpis">
        {card.items.map((item, index) => <div key={index} className="show-kpi">
          <span className="show-kpi-label">{item.label}</span>
          <span className="show-kpi-value">{item.value}</span>
          {item.delta && <span className={`show-kpi-delta ${item.delta.startsWith('-') || item.delta.includes('▼') ? 'down' : 'up'}`}>{item.delta}</span>}
        </div>)}
      </div>
    </div>
  }
  return null
}

export function StatusLine({ text, live }: { text: string; live: boolean }) {
  return <div className={`status-line ${live ? 'live' : ''}`}>
    {live ? <span className="status-spinner" aria-hidden="true" /> : <CircleCheck size={14} />}
    <span>{live ? text : text.replace(/…$/, '')}</span>
  </div>
}

export function ResultCard({ result, summary, onRoutine }: {
  result: ResultPayload; summary: string; onRoutine: (minutes: number) => Promise<void>;
}) {
  const [choosing, setChoosing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const campaign = result.action === 'check_campaign_failures'

  async function choose(minutes: number) {
    setBusy(true)
    try {
      await onRoutine(minutes)
      setDone(true)
      setChoosing(false)
    } finally {
      setBusy(false)
    }
  }

  return <div className="card result-card">
    <div className="card-heading">
      {result.rows.length ? <TriangleAlert size={16} className="warn" /> : <CircleCheck size={16} className="ok" />}
      <strong>{result.title}</strong>
      {result.routine && <span className="card-tag"><Repeat size={12} /> Rotina</span>}
    </div>
    <p className="card-summary">{summary.split('\n')[0]}</p>
    {result.rows.length > 0 && <div className="result-table" role="table" aria-label={result.title}>
      {result.rows.map(row => <div role="row" key={row.lead_id} className="result-row">
        <span role="cell" className="result-main"><strong>{row.name ?? row.lead_id}</strong><small>{campaign ? row.email : row.source}</small></span>
        {campaign && <span role="cell" className="result-error">{row.error}</span>}
        <span role="cell" className={`pill ${campaign && !row.in_crm ? 'warn' : ''}`}>{campaign ? (row.in_crm ? 'No CRM' : 'Fora do CRM') : row.lead_id}</span>
      </div>)}
    </div>}
    <div className="card-footer">
      {result.checked_at && <small>Checado em {timeFormat.format(new Date(result.checked_at))}</small>}
      {!result.routine && !done && !choosing && <button className="text-button small" onClick={() => setChoosing(true)}><Repeat size={14} /> Transformar em rotina</button>}
      {done && <small className="ok"><Check size={13} /> Rotina criada</small>}
    </div>
    {choosing && <div className="routine-picker">
      <span>Repetir esta consulta:</span>
      {intervals.map(option => <button key={option.minutes} className="secondary small" disabled={busy} onClick={() => void choose(option.minutes)}>{option.label}</button>)}
      <button className="icon-button" aria-label="Cancelar" onClick={() => setChoosing(false)}><X size={14} /></button>
      <small className="routine-note">A rotina só consulta. Qualquer tarefa continua esperando o seu OK.</small>
    </div>}
  </div>
}

export function ApprovalCard({ approval, status, text, onDecide }: {
  approval: ApprovalPayload; status: ApprovalStatus; text: string;
  onDecide: (decision: 'approve' | 'reject') => Promise<void>;
}) {
  const [busy, setBusy] = useState<'approve' | 'reject' | null>(null)

  async function decide(decision: 'approve' | 'reject') {
    setBusy(decision)
    try {
      await onDecide(decision)
    } finally {
      setBusy(null)
    }
  }

  return <div className={`card approval-card ${status}`}>
    <div className="card-heading"><ClipboardList size={16} /><strong>Criar {approval.items.length} {approval.items.length === 1 ? 'tarefa' : 'tarefas'} no CRM</strong></div>
    <p className="card-summary">{text}</p>
    <ol className="approval-items">
      {approval.items.map(item => <li key={item.lead_id}>
        <strong>{item.title}</strong>
        <small>{item.lead_name} · {item.email} · responsável: você</small>
      </li>)}
    </ol>
    {status === 'pending' ? <div className="card-actions">
      <button className="primary small" disabled={!!busy} onClick={() => void decide('approve')}><Check size={15} /> {busy === 'approve' ? 'Criando…' : 'Aprovar'}</button>
      <button className="secondary small" disabled={!!busy} onClick={() => void decide('reject')}>{busy === 'reject' ? 'Recusando…' : 'Recusar'}</button>
    </div> : <p className={`decision ${status}`}>{status === 'approved' ? <><Check size={14} /> Aprovado</> : <><X size={14} /> Recusado</>}</p>}
  </div>
}
