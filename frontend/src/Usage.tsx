import { Activity, Gauge, Globe, TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { api, ApiError, errorMessage } from './api'
import type { Usage, UsageLimit } from './api'

const number = new Intl.NumberFormat('pt-BR')
const compact = new Intl.NumberFormat('pt-BR', { notation: 'compact', maximumFractionDigits: 1 })
const weekday = new Intl.DateTimeFormat('pt-BR', { weekday: 'short', timeZone: 'UTC' })
const timeFormat = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'short' })
const providerNames: Record<string, string> = {
  openai: 'OpenAI', gemini: 'Google Gemini', anthropic: 'Claude', xai: 'Grok',
  openai_compatible: 'Servidor', mock: 'Modo mock', ollama: 'Ollama (local)', lmstudio: 'LM Studio (local)',
}
const REFRESH_MS = 30_000

function Stat({ icon, label, value, note, warn }: {
  icon: ReactNode; label: string; value: string; note?: string; warn?: boolean;
}) {
  return <div className={`usage-stat ${warn ? 'warn' : ''}`}>
    <span className="usage-stat-label">{icon}{label}</span>
    <strong>{value}</strong>
    {note && <small>{note}</small>}
  </div>
}

function Credits({ used, monthly }: Usage['credits']) {
  const share = monthly > 0 ? Math.min(1, used / monthly) : 1
  const left = Math.max(0, monthly - used)
  const level = share >= 0.9 ? 'danger' : share >= 0.7 ? 'warn' : ''
  return <div className="usage-credits">
    <div className="usage-credits-head">
      <div><span>Créditos deste mês</span><strong>{number.format(used)}<small> de {number.format(monthly)}</small></strong></div>
      <p>{share >= 1 ? 'A franquia acabou. Compre mais créditos para continuar.' : `Restam ${number.format(left)} respostas de bot até o fim do mês.`}</p>
    </div>
    <div className={`meter ${level}`} role="meter" aria-valuemin={0} aria-valuemax={monthly} aria-valuenow={used}
      aria-label="Créditos usados no mês"><i style={{ width: `${(share * 100).toFixed(1)}%` }} /></div>
  </div>
}

function Daily({ daily }: { daily: Usage['daily'] }) {
  const peak = Math.max(1, ...daily.map(day => day.calls))
  return <div className="usage-panel">
    <h2>Chamadas por dia</h2>
    <div className="usage-bars" role="img" aria-label={`Chamadas nos últimos 7 dias: ${daily.map(day => day.calls).join(', ')}`}>
      {daily.map(day => <div key={day.day} className="usage-bar">
        <span className="usage-bar-value">{day.calls > 0 ? compact.format(day.calls) : ''}</span>
        <span className="usage-bar-track"><i style={{ height: `${(day.calls / peak) * 100}%` }} /></span>
        <span className="usage-bar-day">{weekday.format(new Date(day.day + 'T12:00:00Z')).replace('.', '')}</span>
      </div>)}
    </div>
  </div>
}

function limitText(limit: UsageLimit) {
  const { requests_remaining: requests, requests_limit: requestsMax, tokens_remaining: tokens, tokens_limit: tokensMax, reset } = limit.limits
  const parts: string[] = []
  if (requests !== undefined) parts.push(`${requests}${requestsMax !== undefined ? ` de ${requestsMax}` : ''} requisições`)
  if (tokens !== undefined) parts.push(`${typeof tokens === 'number' ? compact.format(tokens) : tokens}${tokensMax !== undefined ? ` de ${typeof tokensMax === 'number' ? compact.format(tokensMax) : tokensMax}` : ''} tokens`)
  return { remaining: parts.join(' · ') || 'Sem limite informado', reset }
}

export function UsageView({ onExpired }: { onExpired: () => void }) {
  const [usage, setUsage] = useState<Usage | null>(null)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const load = () => api.usage(controller.signal)
      .then(result => { if (!controller.signal.aborted) { setUsage(result); setError('') } })
      .catch(failure => {
        if (controller.signal.aborted) return
        if (failure instanceof ApiError && failure.status === 401) onExpired()
        else setError(errorMessage(failure))
      })
    void load()
    const timer = window.setInterval(() => void load(), REFRESH_MS)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [retry, onExpired])

  return <section className="list-page usage-page">
    <h1>Uso e limites</h1>
    <p className="page-intro">{usage?.scope === 'user'
      ? 'Suas chamadas de IA nos últimos 7 dias. Os créditos são da empresa inteira.'
      : 'Chamadas de IA da empresa, limites dos provedores e navegadores dos bots. Atualiza a cada 30 segundos.'}</p>
    {error && <div className="feedback" role="alert">{error}<button className="text-button" onClick={() => {
      setError('')
      setRetry(value => value + 1)
    }}>Tentar novamente</button></div>}
    {!usage ? !error && <p className="loading" role="status">Carregando uso…</p> : <>
      <Credits {...usage.credits} />
      <div className="usage-stats">
        <Stat icon={<Activity size={15} />} label="Hoje" value={number.format(usage.today.calls)} note={`${compact.format(usage.today.tokens)} tokens`} />
        <Stat icon={<Gauge size={15} />} label="Últimos 7 dias" value={number.format(usage.week.calls)} note={`${compact.format(usage.week.tokens)} tokens`} />
        <Stat icon={<TriangleAlert size={15} />} label="Falhas em 7 dias" value={number.format(usage.week.errors)}
          note={usage.week.rate_limited > 0 ? `${usage.week.rate_limited} por limite do provedor (429)` : 'Nenhum limite estourado'} warn={usage.week.rate_limited > 0} />
        <Stat icon={<Globe size={15} />} label="Navegadores ligados" value={usage.browser.available ? `${usage.browser.sessions} de ${usage.browser.max}` : '—'}
          note={usage.browser.available ? 'Navegadores de bot abertos agora' : 'Serviço de navegador fora do ar'} warn={!usage.browser.available} />
      </div>
      <Daily daily={usage.daily} />
      <div className="usage-panel">
        <h2>Por modelo, últimos 7 dias</h2>
        {usage.models.length === 0 ? <p className="usage-empty">Nenhuma chamada ainda. Mande uma mensagem para um Zaibot e o uso aparece aqui.</p>
          : <div className="usage-table"><table>
            <thead><tr><th>Modelo</th><th>Chamadas</th><th>Entrada</th><th>Saída</th><th>Latência</th><th>Falhas</th></tr></thead>
            <tbody>{usage.models.map(row => <tr key={row.provider + row.model}>
              <td><strong>{row.model}</strong><small>{providerNames[row.provider] ?? row.provider}</small></td>
              <td>{number.format(row.calls)}</td>
              <td>{compact.format(row.tokens_in)}</td>
              <td>{compact.format(row.tokens_out)}</td>
              <td>{number.format(row.avg_latency_ms)} ms</td>
              <td className={row.rate_limited ? 'bad' : ''}>{row.errors}{row.rate_limited ? ` (${row.rate_limited}× 429)` : ''}</td>
            </tr>)}</tbody>
          </table></div>}
      </div>
      <div className="usage-panel">
        <h2>Limites informados pelos provedores</h2>
        {usage.limits.length === 0 ? <p className="usage-empty">OpenAI, Claude e Grok mandam os limites restantes a cada resposta; eles aparecem aqui depois da primeira chamada. O Gemini não informa limites por resposta: confira a cota no console do Google Cloud.</p>
          : <ul className="usage-limits">{usage.limits.map(limit => {
            const text = limitText(limit)
            return <li key={limit.provider + limit.model}>
              <div><strong>{providerNames[limit.provider] ?? limit.provider}</strong><small>{limit.model}</small></div>
              <div><span>{text.remaining}</span><small>Visto em {timeFormat.format(new Date(limit.seen_at))}{text.reset !== undefined ? ` · renova em ${text.reset}` : ''}</small></div>
            </li>
          })}</ul>}
      </div>
    </>}
  </section>
}
