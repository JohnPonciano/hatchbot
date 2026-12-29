import { Check, X } from 'lucide-react'
import type { Message } from './api'

const number = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1 })
const payers: Record<string, string> = {
  pool: 'da franquia do mês', pack: 'dos créditos extras', econ: 'do modo econômico', byok: 'na sua chave de IA, sem descontar da franquia',
}

interface Trace { credits: number; seconds: number; paid_by?: string; sources?: string[] }

const host = (url: string) => { try { return new URL(url).hostname.replace(/^www\./, '') } catch { return '' } }
const lasted = (seconds: number) => seconds < 60 ? `${number.format(Math.max(1, Math.round(seconds)))} s` : `${Math.round(seconds / 60)} min`

function traceOf(message: Message): Trace | null {
  const found = (message.payload as { trace?: Trace } | null)?.trace
  return found && typeof found.credits === 'number' && typeof found.seconds === 'number' ? found : null
}

function stepsOf(message: Message): [string, boolean][] {
  const items = (message.payload as { turn_steps?: unknown } | null)?.turn_steps
  if (!Array.isArray(items)) return []
  return items.filter((item): item is [string, boolean] =>
    Array.isArray(item) && typeof item[0] === 'string' && typeof item[1] === 'boolean').slice(0, 50)
}

/** O que o bot fez para chegar na resposta: habilidades e ferramentas, fontes, custo e tempo. */
export function ReplyTrace({ message }: { message: Message }) {
  const trace = traceOf(message)
  const steps = stepsOf(message)
  if (message.role !== 'assistant' || !(steps.length || trace && (trace.credits > 0 || trace.sources?.length))) return null
  const cost = trace && trace.credits > 0 ? `${number.format(trace.credits)} ${trace.credits === 1 ? 'crédito' : 'créditos'}` : ''
  const sources = (trace?.sources ?? []).filter(url => /^https?:\/\//.test(url) && host(url))
  return <details className="turn-steps">
    <summary>{[steps.length ? `Feito nesta resposta (${steps.length})` : 'Como respondi', cost].filter(Boolean).join(' · ')}</summary>
    <ul>
      {steps.map(([label, ok], index) => <li key={index} className={ok ? 'ok' : 'failed'}>
        {ok ? <Check size={13} /> : <X size={13} />}<span>{label}</span>
      </li>)}
      {steps.length === 0 && <li>Respondi direto, sem usar ferramenta.</li>}
      {sources.map(url => <li key={url}><a href={url} target="_blank" rel="noreferrer">{host(url)}</a></li>)}
      {trace && <li>{cost ? `${cost} ${payers[trace.paid_by ?? ''] ?? ''}`.trim() : 'Sem custo de crédito'} em {lasted(trace.seconds)}</li>}
    </ul>
  </details>
}
