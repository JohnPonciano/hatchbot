import { Activity, AlertTriangle, Bot, Building2, CheckCircle2, Coins, Inbox, Mail, MessageSquare, Sparkles, Users, XCircle } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { api, errorMessage, request, signupSources } from './api'
import type { DayPoint, PlatformCosts, PlatformMetrics } from './api'
import './platformCost.css'

const number = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 0 })
const compact = new Intl.NumberFormat('pt-BR', { notation: 'compact', maximumFractionDigits: 1 })
const money = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' })
const percent = new Intl.NumberFormat('pt-BR', { style: 'percent', maximumFractionDigits: 1 })
const shortDay = new Intl.DateTimeFormat('pt-BR', { day: '2-digit', month: '2-digit', timeZone: 'UTC' })
const longDay = new Intl.DateTimeFormat('pt-BR', { weekday: 'short', day: '2-digit', month: 'short', timeZone: 'UTC' })

function Kpi({ icon, label, value, note }: { icon: ReactNode; label: string; value: string; note?: ReactNode }) {
  return <div className="usage-stat">
    <span className="usage-stat-label">{icon}{label}</span>
    <strong>{value}</strong>
    {note && <small>{note}</small>}
  </div>
}

type Metric = Exclude<keyof DayPoint, 'day'>

export interface ColumnPoint { key: string; tick: string; label: string; value: number }

/** Colunas de uma série só (pequenos múltiplos), com dica ao passar o mouse e eixo discreto. */
export function Columns({ title, unit, points, caption, average }: { title: string; unit: string; points: ColumnPoint[]; caption: string; average?: boolean }) {
  const [hover, setHover] = useState<number | null>(null)
  const values = points.map(point => point.value)
  const total = values.reduce((sum, value) => sum + value, 0)
  const max = Math.max(1, ...values)
  const width = 300
  const height = 96
  const slot = width / Math.max(1, values.length)
  const bar = Math.min(24, Math.max(2, slot - 2))
  const shown = hover ?? values.length - 1
  const point = points[shown]

  return <figure className="platform-chart">
    <figcaption>
      <span>{title}</span>
      <strong>{number.format(average ? total / Math.max(1, values.length) : total)}</strong>
      <small>{average ? `por dia, em média, ${caption}` : caption}</small>
    </figcaption>
    <div className="platform-chart-plot" onMouseLeave={() => setHover(null)}>
      {point && <div className="platform-chart-tip" role="status" aria-live="polite">
        {point.label}: <b>{number.format(point.value)}</b> {unit}
      </div>}
      <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" role="img"
        aria-label={`${title}: ${number.format(total)} ${unit} ${caption}, máximo de ${number.format(max)}.`}>
        <line x1="0" x2={width} y1={height - 0.5} y2={height - 0.5} className="platform-chart-base" />
        {values.map((value, index) => {
          const h = value ? Math.max(2, (value / max) * (height - 6)) : 0
          const x = index * slot + (slot - bar) / 2
          const y = height - h
          const r = Math.min(4, bar / 2, h)
          return <g key={points[index].key}>
            {h > 0 && <path className={`platform-chart-bar${hover === index ? ' active' : ''}`}
              d={`M${x},${height} V${y + r} Q${x},${y} ${x + r},${y} H${x + bar - r} Q${x + bar},${y} ${x + bar},${y + r} V${height} Z`} />}
            <rect x={index * slot} y="0" width={slot} height={height} fill="transparent"
              onMouseEnter={() => setHover(index)} />
          </g>
        })}
      </svg>
      <div className="platform-chart-axis">
        <span>{points[0]?.tick ?? ''}</span>
        <span>pico {compact.format(max)}</span>
        <span>{points[points.length - 1]?.tick ?? ''}</span>
      </div>
    </div>
  </figure>
}

function DailyColumns({ title, unit, series, metric, average }: { title: string; unit: string; series: DayPoint[]; metric: Metric; average?: boolean }) {
  return <Columns title={title} unit={unit} average={average} caption="nos últimos 30 dias" points={series.map((point, index) => ({
    key: point.day,
    tick: index === series.length - 1 ? 'hoje' : shortDay.format(new Date(point.day)),
    label: longDay.format(new Date(point.day)),
    value: Number(point[metric]),
  }))} />
}

export function HorizontalBars({ rows }: { rows: { label: string; value: number; note?: string }[] }) {
  const max = Math.max(1, ...rows.map(row => row.value))
  return <ul className="platform-hbars">
    {rows.map(row => <li key={row.label} title={`${row.label}: ${number.format(row.value)}${row.note ? ` · ${row.note}` : ''}`}>
      <span className="platform-hbars-label">{row.label}</span>
      <span className="platform-hbars-track"><i style={{ width: `${(row.value / max) * 100}%` }} /></span>
      <span className="platform-hbars-value">{number.format(row.value)}{row.note && <small> {row.note}</small>}</span>
    </li>)}
  </ul>
}

function Health({ ok, warn, label, detail }: { ok: boolean; warn?: boolean; label: string; detail: string }) {
  const Icon = ok ? CheckCircle2 : warn ? AlertTriangle : XCircle
  const state = ok ? 'ok' : warn ? 'warn' : 'bad'
  return <li className={`platform-health-item ${state}`}>
    <Icon size={16} aria-hidden />
    <div><strong>{label}</strong><small>{ok ? 'Funcionando' : warn ? 'Atenção' : 'Fora do ar'} · {detail}</small></div>
  </li>
}

function minutes(seconds: number | null) {
  if (!seconds) return 'nenhuma esperando'
  return seconds < 120 ? `a mais antiga espera há ${seconds}s` : `a mais antiga espera há ${Math.round(seconds / 60)} min`
}

const usd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 })

function CostsSection() {
  const [costs, setCosts] = useState<PlatformCosts | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    api.platformCosts(controller.signal)
      .then(value => { if (!controller.signal.aborted) setCosts(value) })
      .catch(() => { if (!controller.signal.aborted) setFailed(true) })
    return () => controller.abort()
  }, [])
  const t = costs?.token_plan
  const go = costs?.opencode_go
  const goRows = go?.usage ? Object.entries(go.usage).map(([name, meter]) => ({
    label: name === 'rolling' ? 'Janela de 5h' : name === 'weekly' ? 'Semana' : 'Mês',
    value: meter.percent,
    note: meter.status === 'ok' ? '' : meter.status,
  })) : []
  return <section className="platform-section">
    <h2>Custos e cotas</h2>
    {failed ? <p className="usage-empty">Não consegui carregar os custos agora.</p>
      : !costs ? <p className="loading" role="status">Carregando custos…</p>
      : <>
        <div className="usage-stats platform-kpis">
          <Kpi icon={<Coins size={15} />} label="Token Plan · estimativa (30 dias)"
            value={usd.format(t?.estimated_usd_30d ?? 0)}
            note={`${compact.format((t?.tokens_in_30d ?? 0) + (t?.tokens_out_30d ?? 0))} tokens · ${number.format(t?.calls_30d ?? 0)} chamadas. Valor pay-as-you-go de referência — o plano é pacote fixo`} />
          <Kpi icon={<Mail size={15} />} label="Envio de e-mail"
            value={costs.sendgrid.provider ?? 'Não configurado'}
            note={costs.sendgrid.status === 'ok'
              ? `${number.format(costs.sendgrid.delivered_30d ?? 0)} entregues · ${number.format(costs.sendgrid.requests_30d ?? 0)} envios (30 dias)`
              : costs.sendgrid.issue ?? 'Estatísticas indisponíveis no provedor'} />
          <Kpi icon={<Sparkles size={15} />} label="OpenCode Go"
            value={go?.status === 'ok' ? 'Ativo' : go?.status === 'no_go' ? 'Sem Go ativo' : 'Sem chave'}
            note={go?.status === 'ok' ? 'Uso das cotas abaixo' : 'Contrate o Go e configure a chave no ambiente para ver o consumo'} />
        </div>
        {goRows.length > 0 && <HorizontalBars rows={goRows} />}
      </>}
  </section>
}

/** Uma pergunta curta direto para a IA reserva, sem derrubar a principal. */
function ReserveTest() {
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<{ ok: boolean; detail: string } | null>(null)
  return <div className="platform-reserve">
    <button type="button" className="secondary small" disabled={busy} onClick={() => {
      setBusy(true)
      setResult(null)
      request<{ ok: boolean; detail: string }>('/platform/reserve/test', { method: 'POST' }).then(setResult)
        .catch(failure => setResult({ ok: false, detail: errorMessage(failure) })).finally(() => setBusy(false))
    }}>{busy ? 'Testando…' : 'Testar IA reserva'}</button>
    {result && <p className={result.ok ? 'integration-success' : 'form-error'} role="status">{result.detail}</p>}
  </div>
}

export function PlatformOverviewView({ data, openCompany, openSignups }: {
  data: PlatformMetrics; openCompany: (id: string) => void; openSignups: () => void
}) {
  const { kpis, health, services } = data
  const errorRate = kpis.ai.calls ? kpis.ai.errors / kpis.ai.calls : 0
  const [table, setTable] = useState(false)

  return <div className="platform-overview">
    {data.cost.items.length > 0 && <section className="platform-section platform-cost" role="status">
      <h2><AlertTriangle size={16} aria-hidden /> Custo de IA acima do limite</h2>
      <ul>{data.cost.items.map(item => <li key={`${item.company_id}${item.day}`}>
        <button type="button" className="link-button" onClick={() => openCompany(item.company_id)}>{item.name}</button>
        <span>{longDay.format(new Date(item.day))}</span><strong>{usd.format(item.usd)}</strong>
      </li>)}</ul>
      <p className="muted">Estimativa dos últimos 7 dias. O limite é {usd.format(data.cost.limit_usd)} por empresa e por dia, e nada foi bloqueado.</p>
    </section>}
    <div className="usage-stats platform-kpis">
      <Kpi icon={<Sparkles size={15} />} label="IA principal"
        value={data.primary_ai.model ?? data.primary_ai.provider}
        note={`${data.primary_ai.provider}${data.primary_ai.host ? ` · ${data.primary_ai.host}` : ''} · configuração atual do servidor`} />
      {data.mail && <Kpi icon={<Mail size={15} />} label="Envio de e-mail"
        value={data.mail.provider ?? 'Configuração pendente'}
        note={data.mail.issue ?? 'Provedor configurado no servidor'} />}
      <Kpi icon={<Coins size={15} />} label="Créditos disponíveis (sua empresa)"
        value={data.own_credits.mode === 'byok' ? 'Chave própria' : number.format(
          Math.max(0, data.own_credits.month.limit - data.own_credits.month.used) + data.own_credits.packs_left
        )}
        note={data.own_credits.mode === 'byok'
          ? 'O saldo do provedor externo não está disponível neste painel'
          : `${number.format(Math.max(0, data.own_credits.month.limit - data.own_credits.month.used))} da franquia · ${number.format(data.own_credits.packs_left)} extras; limites diários também se aplicam`} />
    </div>
    <div className="usage-stats platform-kpis">
      <Kpi icon={<Building2 size={15} />} label="Empresas" value={number.format(kpis.companies)} note={`+${number.format(kpis.companies_new)} em 30 dias`} />
      <Kpi icon={<Users size={15} />} label="Pessoas ativas (mês)" value={number.format(kpis.mau)}
        note={`${number.format(kpis.dau)} hoje · ${number.format(kpis.wau)} na semana · ${number.format(kpis.users)} contas`} />
      <Kpi icon={<MessageSquare size={15} />} label="Mensagens (30 dias)" value={number.format(kpis.messages)}
        note={`${number.format(kpis.bots)} bots · +${number.format(kpis.bots_new)} novos`} />
      <Kpi icon={<Sparkles size={15} />} label="Chamadas de IA (30 dias)" value={number.format(kpis.ai.calls)}
        note={`${percent.format(errorRate)} com erro · ${number.format(kpis.ai.latency_ms)} ms em média`} />
      <Kpi icon={<Coins size={15} />} label="Créditos usados (30 dias)" value={number.format(kpis.credits_30d)}
        note={`${compact.format(kpis.ai.tokens)} tokens`} />
      <Kpi icon={<Coins size={15} />} label="Receita (30 dias)" value={money.format(kpis.revenue_cents / 100)} note="Pacotes de créditos pagos" />
      <button type="button" className="usage-stat platform-kpi-link" onClick={openSignups}>
        <span className="usage-stat-label"><Inbox size={15} />Cadastros</span>
        <strong>{number.format(kpis.signups_pending)}</strong>
        <small>aguardando · {number.format(kpis.signups_new)} pedidos em 30 dias</small>
      </button>
    </div>

    <CostsSection />
    <section className="platform-section">
      <div className="platform-section-head">
        <h2>Últimos 30 dias</h2>
        <button type="button" className="text-button" onClick={() => setTable(value => !value)}>{table ? 'Ver gráficos' : 'Ver tabela'}</button>
      </div>
      {table ? <div className="platform-table-wrap"><table className="platform-table">
        <thead><tr><th>Dia</th><th>Mensagens</th><th>Pessoas usando IA</th><th>Créditos</th><th>Novas contas</th><th>Novas empresas</th></tr></thead>
        <tbody>{[...data.series].reverse().map(point => <tr key={point.day}>
          <td>{longDay.format(new Date(point.day))}</td><td>{number.format(point.messages)}</td><td>{number.format(point.people)}</td>
          <td>{number.format(point.credits)}</td><td>{number.format(point.users)}</td><td>{number.format(point.companies)}</td>
        </tr>)}</tbody>
      </table></div> : <div className="platform-charts">
        <DailyColumns title="Mensagens enviadas" unit="mensagens" series={data.series} metric="messages" />
        <DailyColumns title="Pessoas usando IA" unit="pessoas" series={data.series} metric="people" average />
        <DailyColumns title="Créditos consumidos" unit="créditos" series={data.series} metric="credits" />
        <DailyColumns title="Novas contas" unit="contas" series={data.series} metric="users" />
      </div>}
    </section>

    <div className="platform-grid">
      <section className="platform-section">
        <h2>Empresas que mais usam</h2>
        {data.top_companies.length === 0 ? <p className="usage-empty">Ninguém usou nos últimos 30 dias.</p>
          : <div className="platform-table-wrap"><table className="platform-table">
            <thead><tr><th>Empresa</th><th>Créditos</th><th>Chamadas</th><th>Pessoas</th><th>Mensagens</th></tr></thead>
            <tbody>{data.top_companies.map(company => <tr key={company.id}>
              <td><button type="button" className="link-button" onClick={() => openCompany(company.id)}>{company.name}</button>
                {company.suspended_at && <span className="platform-tag danger">suspensa</span>}</td>
              <td>{number.format(company.credits)}</td><td>{number.format(company.calls)}</td>
              <td>{number.format(company.people)}</td><td>{number.format(company.messages)}</td>
            </tr>)}</tbody>
          </table></div>}
      </section>

      <section className="platform-section">
        <h2>Saúde do sistema</h2>
        <ul className="platform-health">
          <Health ok label="Banco de dados" detail="respondendo" />
          <Health ok={services.browser.available} label="Navegador dos bots"
            detail={services.browser.available ? `${services.browser.sessions} de ${services.browser.max} sessões abertas` : 'sem resposta do serviço'} />
          <Health ok={services.workstation.configured} warn={!services.workstation.configured} label="Máquina de desenvolvimento"
            detail={services.workstation.configured ? 'configurada' : 'não configurada'} />
          <Health ok={(health.jobs.oldest_queued_seconds ?? 0) < 600} warn label="Fila de tarefas dos bots"
            detail={`${health.jobs.running} rodando · ${health.jobs.queued} na fila, ${minutes(health.jobs.oldest_queued_seconds)}`} />
          <Health ok={!health.routines.failing && !health.routines.late} warn label="Rotinas"
            detail={`${health.routines.active} ativas · ${health.routines.failing} com erro · ${health.routines.late} atrasadas`} />
          <Health ok={errorRate < 0.05} warn={errorRate < 0.2} label="Provedores de IA"
            detail={`${percent.format(errorRate)} das chamadas com erro em 30 dias`} />
          <Health ok={data.reserve.configured && !data.reserve.answered && !data.reserve.failed} warn label="IA reserva"
            detail={!data.reserve.configured ? 'não configurada: se a principal cair, os bots param'
              : data.reserve.answered || data.reserve.failed ? `${number.format(data.reserve.answered)} respostas e ${number.format(data.reserve.failed)} falhas nas últimas 24h: a principal está instável`
                : 'pronta, sem uso nas últimas 24h'} />
        </ul>
        <ReserveTest />
      </section>

      <section className="platform-section">
        <h2>Por onde nos conhecem</h2>
        {data.sources.length === 0 ? <p className="usage-empty">Nenhum pedido de cadastro ainda.</p>
          : <HorizontalBars rows={data.sources.map(row => ({
            label: signupSources[row.source] ?? row.source, value: row.total, note: `${row.approved} aprovados`,
          }))} />}
      </section>

      <section className="platform-section">
        <h2>Modelos de IA (30 dias)</h2>
        {data.models.length === 0 ? <p className="usage-empty">Nenhuma chamada de IA ainda.</p>
          : <div className="platform-table-wrap"><table className="platform-table">
            <thead><tr><th>Modelo</th><th>Chamadas</th><th>Erros</th><th>Tokens</th><th>Latência</th></tr></thead>
            <tbody>{data.models.map(row => <tr key={`${row.provider}/${row.model}`}>
              <td><strong>{row.model}</strong><small>{row.provider}</small></td>
              <td>{number.format(row.calls)}</td>
              <td>{row.errors ? percent.format(row.errors / row.calls) : '—'}</td>
              <td>{compact.format(row.tokens_in + row.tokens_out)}</td>
              <td>{number.format(row.latency_ms)} ms</td>
            </tr>)}</tbody>
          </table></div>}
      </section>
    </div>
    <p className="platform-footnote"><Activity size={13} /> Pessoa ativa = abriu o ZaiZai no período. <Bot size={13} /> "Pessoas usando IA" conta quem teve pelo menos uma resposta de bot no dia.</p>
  </div>
}
