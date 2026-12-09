import { AlertTriangle, ChevronDown, Download, Repeat, ServerCrash, Sparkles } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api } from './api'
import type { PlatformErrors } from './api'
import { downloadCsv, number, when } from './PlatformShared'

const percent = new Intl.NumberFormat('pt-BR', { style: 'percent', maximumFractionDigits: 1 })

const statusNames: Record<number, string> = {
  400: 'pedido inválido', 401: 'chave recusada', 402: 'sem saldo no provedor', 403: 'acesso negado',
  404: 'modelo não encontrado', 408: 'tempo esgotado', 413: 'mensagem grande demais', 429: 'limite de uso do provedor',
  500: 'erro no provedor', 502: 'provedor fora do ar', 503: 'provedor indisponível', 504: 'tempo esgotado no provedor',
}

const routineNames: Record<string, string> = {
  check_campaign_failures: 'Disparos que falharam', check_missing_leads: 'Leads fora do CRM', check_computer: 'Conferência do computador',
}

export function ErrorsView({ companies, company, setCompany, openCompany, fail }: {
  companies: { id: string; name: string }[]
  company: string
  setCompany: (id: string) => void
  openCompany: (id: string) => void
  fail: (failure: unknown) => void
}) {
  const [days, setDays] = useState(7)
  const [data, setData] = useState<PlatformErrors | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    api.platformErrors(days, company, controller.signal).then(setData)
      .catch(failure => { if (!controller.signal.aborted) fail(failure) })
    return () => controller.abort()
  }, [days, company, fail])

  const rate = data?.summary.ai_calls ? data.summary.ai_errors / data.summary.ai_calls : 0

  return <div className="platform-errors">
    <div className="platform-toolbar">
      <select aria-label="Período" value={days} onChange={event => setDays(Number(event.target.value))}>
        <option value={1}>Últimas 24 horas</option><option value={7}>Últimos 7 dias</option><option value={30}>Últimos 30 dias</option><option value={90}>Últimos 90 dias</option>
      </select>
      <select aria-label="Empresa" value={company} onChange={event => setCompany(event.target.value)}>
        <option value="">Todas as empresas</option>
        {companies.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select>
      {data && <button className="text-button" onClick={() => downloadCsv('erros-ia', ['Quando', 'Empresa', 'Pessoa', 'Bot', 'Provedor', 'Modelo', 'Status'],
        data.ai.map(row => [when.format(new Date(row.created_at)), row.company, row.person, row.bot, row.provider, row.model, row.status]))}>
        <Download size={15} /> Exportar CSV</button>}
    </div>
    {!data ? <p className="loading" role="status">Carregando erros…</p> : <>
      <div className="usage-stats">
        <div className="usage-stat"><span className="usage-stat-label"><Sparkles size={15} />Erros de IA</span>
          <strong>{number.format(data.summary.ai_errors)}</strong><small>{percent.format(rate)} de {number.format(data.summary.ai_calls)} chamadas</small></div>
        <div className="usage-stat"><span className="usage-stat-label"><ServerCrash size={15} />Erros do sistema</span>
          <strong>{number.format(data.summary.app_errors)}</strong><small>Falhas inesperadas da API e do worker</small></div>
        <div className="usage-stat"><span className="usage-stat-label"><Repeat size={15} />Rotinas com erro</span>
          <strong>{number.format(data.summary.routines_failing)}</strong><small>Ativas, falharam na última vez</small></div>
      </div>

      <section className="platform-section">
        <h2>Erros de IA agrupados</h2>
        {data.groups.length === 0 ? <p className="usage-empty">Nenhum erro de IA no período.</p>
          : <div className="platform-table-wrap"><table className="platform-table">
            <thead><tr><th>Empresa</th><th>Modelo</th><th>Erro</th><th>Vezes</th><th>Última</th></tr></thead>
            <tbody>{data.groups.map(row => <tr key={`${row.company_id}-${row.provider}-${row.model}-${row.status}`}>
              <td><button type="button" className="link-button" onClick={() => openCompany(row.company_id)}>{row.company}</button></td>
              <td><strong>{row.model}</strong><small>{row.provider}</small></td>
              <td><span className="platform-status-code"><AlertTriangle size={13} aria-hidden /> {row.status}</span> <small>{statusNames[row.status] ?? 'erro'}</small></td>
              <td>{number.format(row.total)}</td><td>{when.format(new Date(row.last_at))}</td>
            </tr>)}</tbody>
          </table></div>}
      </section>

      <section className="platform-section">
        <h2>Erros do sistema</h2>
        {data.app.length === 0 ? <p className="usage-empty">Nenhuma falha inesperada no período.</p>
          : <ul className="platform-error-list">{data.app.map(item => <li key={item.id}>
            <details>
              <summary>
                <ChevronDown size={14} aria-hidden />
                <span><strong>{item.error}</strong>
                  <small>{item.source === 'api' ? `${item.method ?? ''} ${item.path ?? ''}` : `worker · ${item.path ?? ''}`}
                    {item.company && ` · ${item.company}`}{item.person && ` · ${item.person}`} · {when.format(new Date(item.created_at))}</small></span>
              </summary>
              {item.detail && <pre>{item.detail}</pre>}
            </details>
          </li>)}</ul>}
      </section>

      <section className="platform-section">
        <h2>Rotinas falhando</h2>
        {data.routines.length === 0 ? <p className="usage-empty">Todas as rotinas ativas rodaram sem erro.</p>
          : <div className="platform-table-wrap"><table className="platform-table">
            <thead><tr><th>Empresa</th><th>Bot</th><th>Rotina</th><th>Erro</th><th>Última vez</th></tr></thead>
            <tbody>{data.routines.map(row => <tr key={row.id}>
              <td><button type="button" className="link-button" onClick={() => openCompany(row.company_id)}>{row.company}</button></td>
              <td>{row.bot ?? '—'}</td>
              <td>{routineNames[row.action] ?? row.action}{row.target && <small>{row.target}</small>}</td>
              <td className="platform-wrap">{row.last_error}</td>
              <td>{row.last_run_at ? when.format(new Date(row.last_run_at)) : '—'}</td>
            </tr>)}</tbody>
          </table></div>}
      </section>

      {data.ai.length > 0 && <section className="platform-section">
        <h2>Últimos erros de IA</h2>
        <div className="platform-table-wrap"><table className="platform-table">
          <thead><tr><th>Quando</th><th>Empresa</th><th>Quem</th><th>Modelo</th><th>Status</th></tr></thead>
          <tbody>{data.ai.map(row => <tr key={row.id}>
            <td>{when.format(new Date(row.created_at))}</td>
            <td><button type="button" className="link-button" onClick={() => openCompany(row.company_id)}>{row.company}</button></td>
            <td>{row.person ?? '—'}{row.bot && <small>{row.bot}</small>}</td>
            <td>{row.model}<small>{row.provider}</small></td>
            <td>{row.status} <small>{statusNames[row.status] ?? ''}</small></td>
          </tr>)}</tbody>
        </table></div>
      </section>}
    </>}
  </div>
}
