import { AlertTriangle, Ban, Bot, Building2, LogIn, LogOut, Mail, RotateCcw, Send, Trash2, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api } from './api'
import type { ApprovedSignup, PlatformCompanyDetail, User, WorkspaceRole } from './api'
import { Columns, HorizontalBars } from './PlatformOverview'
import { eventLabel } from './auditLabels'
import { ago, ApprovedNotice, day, money, number, when } from './PlatformShared'
import type { Run } from './PlatformShared'
import { CompanyBilling } from './PlatformBilling'

const monthName = new Intl.DateTimeFormat('pt-BR', { month: 'short', timeZone: 'UTC' })
const monthLong = new Intl.DateTimeFormat('pt-BR', { month: 'long', year: 'numeric', timeZone: 'UTC' })
const percent = new Intl.NumberFormat('pt-BR', { style: 'percent', maximumFractionDigits: 1 })
const tiers: Record<string, string> = { auto: 'Automático', rapido: 'Rápido', equilibrado: 'Equilibrado', avancado: 'Avançado' }
const sources: Record<string, string> = { pool: 'franquia', pack: 'pacote', econ: 'econômico', byok: 'chave própria' }

function plural(count: number, one: string, many: string) {
  return `${number.format(count)} ${count === 1 ? one : many}`
}

function tierLabel(label: string) {
  const [tier, source] = label.split(' · ')
  return `${tiers[tier] ?? tier} · ${sources[source] ?? source}`
}

export function CompanyDrawer({ companyId, me, version, run, onClose, onImpersonate, onShowErrors, fail }: {
  companyId: string
  me: User
  version: number
  run: Run
  onClose: () => void
  onImpersonate: (id: string, name: string) => void
  onShowErrors: (id: string) => void
  fail: (failure: unknown) => void
}) {
  const [data, setData] = useState<PlatformCompanyDetail | null>(null)
  const [name, setName] = useState('')
  const [notes, setNotes] = useState('')
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<WorkspaceRole>('admin')
  const [invited, setInvited] = useState<ApprovedSignup | null>(null)
  const [planName, setPlanName] = useState('essencial')
  const [extraBots, setExtraBots] = useState(0)
  const [extraSeats, setExtraSeats] = useState(0)
  const [extraMachines, setExtraMachines] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    api.platformCompanyDetail(companyId, controller.signal).then(detail => {
      setData(detail)
      setName(detail.name)
      setNotes(detail.notes)
      setPlanName(detail.plan)
      setExtraBots(detail.extra_bots)
      setExtraSeats(detail.extra_seats)
      setExtraMachines(detail.extra_machines)
    }).catch(failure => { if (!controller.signal.aborted) fail(failure) })
    return () => controller.abort()
  }, [companyId, version, fail])

  useEffect(() => {
    const close = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    window.addEventListener('keydown', close)
    return () => window.removeEventListener('keydown', close)
  }, [onClose])

  function saveDetails(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!data) return
    void run(() => api.platformCompany(data.id, {
      ...(name.trim() !== data.name ? { name: name.trim() } : {}),
      ...(notes !== data.notes ? { notes } : {}),
    }), 'Ficha da empresa salva.')
  }

  function invite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!data) return
    void run(async () => {
      setInvited(await api.platformInvite(data.id, email.trim(), role))
      setEmail('')
    }, `Convite criado para ${email.trim()}.`)
  }

  const used = data?.usage[data.usage.length - 1]?.credits ?? 0
  const share = data?.monthly_credits ? Math.min(1, used / data.monthly_credits) : 1
  const ai = data?.consumption.ai
  const suspended = Boolean(data?.suspended_at)
  const own = data?.id === me.company_id

  return <div className="drawer-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) onClose() }}>
    <aside className="drawer platform-drawer" role="dialog" aria-modal="true" aria-label={data ? `Ficha de ${data.name}` : 'Ficha da empresa'}>
      <header className="drawer-header">
        <div>
          <strong>{data?.name ?? 'Carregando…'}</strong>
          {data && <small className="platform-drawer-sub">
            {data.is_demo && <span className="platform-tag">demonstração</span>}
            {suspended && <span className="platform-tag danger">suspensa</span>}
            cliente desde {day.format(new Date(data.created_at))}
          </small>}
        </div>
        <button className="icon-button" aria-label="Fechar" onClick={onClose}><X size={18} /></button>
      </header>
      {!data ? <p className="loading" role="status">Carregando ficha…</p> : <div className="drawer-body platform-drawer-body">
        <div className="platform-drawer-actions">
          <button className={suspended ? 'secondary' : 'text-button danger-text'} disabled={own && !suspended} onClick={() => {
            if (!suspended && !window.confirm(`Suspender ${data.name}? Todo mundo dela sai do ZaiZai na hora.`)) return
            void run(() => api.platformCompany(data.id, { suspended: !suspended }), suspended ? `${data.name} reativada.` : `${data.name} suspensa.`)
          }}>{suspended ? <><RotateCcw size={15} /> Reativar</> : <><Ban size={15} /> Suspender</>}</button>
          <button className="text-button" onClick={() => {
            if (!window.confirm(`Desconectar todo mundo de ${data.name}? Cada pessoa vai precisar entrar de novo.`)) return
            void run(() => api.platformEndCompanySessions(data.id), `Sessões de ${data.name} encerradas.`)
          }}><LogOut size={15} /> Desconectar todos</button>
          <button className="text-button" onClick={() => onShowErrors(data.id)}><AlertTriangle size={15} /> Ver erros</button>
          {!own && <button className="text-button danger-text" onClick={() => {
            if (!window.confirm(`Remover ${data.name} e TODOS os dados dela (usuários, bots, conversas)? Isso não tem volta.`)) return
            void run(async () => { await api.deleteCompany(data.id); onClose() }, `${data.name} removida.`)
          }}><Trash2 size={15} /> Remover empresa</button>}
          {!own && <button className="text-button" disabled={suspended} onClick={() => {
            if (!window.confirm(`Acessar ${data.name} como super admin por até 1 hora? Você entra com a sua conta, com papel de administradora da empresa, e isso fica registrado.`)) return
            void run(async () => {
              await api.platformCompanyAccess(data.id)
              window.location.assign('/')
            }, `Acessando ${data.name}…`)
          }}><Building2 size={15} /> Acessar empresa</button>}
        </div>

        <section className="platform-drawer-section">
          <h3>Consumo</h3>
          <div className="platform-mini-stats">
            <div><small>Créditos neste mês</small><strong>{number.format(used)}</strong>
              <span>de {number.format(data.monthly_credits)} da franquia</span>
              <div className={`meter ${share >= 1 ? 'danger' : share >= 0.8 ? 'warn' : ''}`}><i style={{ width: `${(share * 100).toFixed(1)}%` }} /></div></div>
            <div><small>Chamadas de IA (30 dias)</small><strong>{number.format(ai?.calls ?? 0)}</strong>
              <span>{ai?.calls ? `${percent.format(ai.errors / ai.calls)} com erro · ${number.format(ai.latency_ms)} ms` : 'sem uso'}</span></div>
            <div><small>Tokens (30 dias)</small><strong>{number.format(ai?.tokens ?? 0)}</strong>
              <span>{plural(data.members.filter(member => !member.disabled_at).length, 'pessoa', 'pessoas')} · {plural(data.bots.length, 'bot', 'bots')}</span></div>
          </div>
          <div className="platform-plan">
            <div className="platform-plan-head"><strong>Plano {data.plan_limits.label}</strong>
              <span className="muted">{number.format(data.plan_limits.monthly_credits)} créditos/mês incluídos</span></div>
            <HorizontalBars rows={[
              { label: 'Bots', value: data.plan_usage.bots, note: `de ${number.format(data.plan_limits.bots)}` },
              { label: 'Usuários', value: data.plan_usage.users, note: data.plan_limits.users === null ? 'sem teto' : `de ${number.format(data.plan_limits.users)}` },
              { label: 'Máquinas agora', value: data.plan_usage.machines_running, note: `de ${number.format(data.plan_limits.machines)} simultâneas` },
            ]} />
            <form className="platform-inline-form" onSubmit={event => {
              event.preventDefault()
              void run(() => api.platformCompany(data.id, {
                plan: planName, extra_bots: extraBots, extra_seats: extraSeats,
                extra_machines: extraMachines,
              }), `Plano de ${data.name} atualizado.`)
            }}>
              <label>Plano<select value={planName} onChange={event => setPlanName(event.target.value)}>
                <option value="personal">Personal</option>
                <option value="starter">Starter</option>
                <option value="equipe">Equipe</option>
                <option value="essencial">Essencial (antigo)</option>
                <option value="profissional">Profissional (antigo)</option>
                <option value="escala">Escala (antigo)</option>
              </select></label>
              <label>Bots extras<input type="number" min={0} max={100000} value={extraBots}
                onChange={event => setExtraBots(Number(event.target.value))} /></label>
              <label>Assentos extras<input type="number" min={0} max={100000} value={extraSeats}
                onChange={event => setExtraSeats(Number(event.target.value))} /></label>
              <label>Máquinas extras<input type="number" min={0} max={1000} value={extraMachines}
                onChange={event => setExtraMachines(Number(event.target.value))} /></label>
              <button className="secondary small">Salvar plano e extras</button>
            </form>
            <small className="muted">Trocar de plano redefine a franquia mensal para a do plano; créditos extras de pacotes continuam valendo.</small>
          </div>
          <Columns title="Créditos por mês" unit="créditos" caption="nos últimos 6 meses" points={data.usage.map(month => ({
            key: month.month, tick: monthName.format(new Date(month.month)),
            label: `${monthLong.format(new Date(month.month))} · ${number.format(month.calls)} chamadas`, value: month.credits,
          }))} />
          <div className="platform-drawer-split">
            <div><h4>Por bot (30 dias)</h4>{data.consumption.bots.length ? <HorizontalBars rows={data.consumption.bots.map(row => ({ label: row.label, value: row.credits, note: `${row.uses}×` }))} /> : <p className="usage-empty">Sem consumo.</p>}</div>
            <div><h4>Por pessoa (30 dias)</h4>{data.consumption.people.length ? <HorizontalBars rows={data.consumption.people.map(row => ({ label: row.label, value: row.credits, note: `${row.uses}×` }))} /> : <p className="usage-empty">Sem consumo.</p>}</div>
          </div>
          {data.consumption.tiers.length > 0 && <div><h4>Por nível e origem (30 dias)</h4>
            <HorizontalBars rows={data.consumption.tiers.map(row => ({ label: tierLabel(row.label), value: row.credits, note: `${row.uses}×` }))} /></div>}
        </section>

        <CompanyBilling key={`${data.id}${data.plan_status}${data.trial_ends_at}${data.payment_link}`} company={data} run={run} />

        <section className="platform-drawer-section">
          <h3>Pessoas</h3>
          <ul className="platform-members">{data.members.map(member => <li key={member.id} className={member.disabled_at ? 'disabled' : ''}>
            <div>
              <strong>{member.name}{member.role === 'admin' && <span className="platform-tag">admin</span>}
                {member.platform_admin && <span className="platform-tag gold">super admin</span>}
                {member.disabled_at && <span className="platform-tag danger">desativado</span>}</strong>
              <small>{member.email} · {member.online ? <span className="platform-online">conectado</span> : 'sem sessão'} · visto {ago(member.last_seen_at)}</small>
            </div>
            <div className="platform-member-actions">
              {!member.platform_admin && !member.disabled_at && !suspended && member.id !== me.id &&
                <button className="text-button" onClick={() => onImpersonate(member.id, member.name)}><LogIn size={15} /> Entrar como</button>}
              {member.online && member.id !== me.id &&
                <button className="text-button" onClick={() => void run(() => api.platformEndUserSessions(member.id), `${member.name} foi desconectado.`)}><LogOut size={15} /> Desconectar</button>}
            </div>
          </li>)}</ul>
          {invited && <ApprovedNotice approved={invited} onClose={() => setInvited(null)} />}
          <form className="platform-inline-form" onSubmit={invite}>
            <label>Convidar pessoa<input type="email" required maxLength={254} placeholder="email@empresa.com" value={email} onChange={event => setEmail(event.target.value)} /></label>
            <select aria-label="Papel do convite" value={role} onChange={event => setRole(event.target.value === 'member' ? 'member' : 'admin')}>
              <option value="admin">Admin</option><option value="member">Membro</option>
            </select>
            <button className="secondary"><Send size={15} /> Convidar</button>
          </form>
          {data.invites.length > 0 && <ul className="platform-plain-list">{data.invites.map(item => <li key={item.id}>
            <Mail size={14} /> {item.email} · {item.role === 'admin' ? 'admin' : 'membro'} · vence {when.format(new Date(item.expires_at))}
          </li>)}</ul>}
        </section>

        <section className="platform-drawer-section">
          <h3>Bots ({data.bots.length})</h3>
          {data.bots.length === 0 ? <p className="usage-empty">Nenhum bot criado.</p>
            : <ul className="platform-plain-list">{data.bots.map(item => <li key={item.id}>
              <Bot size={14} /> <strong>{item.name}</strong> · {tiers[item.model_tier] ?? item.model_tier} · de {item.owner} · usado {ago(item.last_used)}
            </li>)}</ul>}
        </section>

        <section className="platform-drawer-section">
          <h3>Ficha interna</h3>
          <form className="platform-notes" onSubmit={saveDetails}>
            <label>Nome da empresa<input value={name} maxLength={100} required onChange={event => setName(event.target.value)} /></label>
            <label>Anotações da equipe <small>(só super admins veem)</small>
              <textarea value={notes} maxLength={4000} rows={4} placeholder="Contato, plano combinado, histórico de suporte…" onChange={event => setNotes(event.target.value)} /></label>
            <button className="secondary" disabled={name.trim() === data.name && notes === data.notes}>Salvar ficha</button>
          </form>
        </section>

        {data.packs.length > 0 && <section className="platform-drawer-section">
          <h3>Pacotes de créditos</h3>
          <ul className="platform-plain-list">{data.packs.map(pack => <li key={pack.id}>
            {pack.sku === 'grant' ? 'Cortesia' : pack.sku} · {number.format(pack.used)} de {number.format(pack.credits)} usados
            {pack.price_cents > 0 && ` · ${money.format(pack.price_cents / 100)}`}
            {pack.paid_at ? ` · ${day.format(new Date(pack.paid_at))}` : pack.cancelled_at ? ' · cancelado' : ' · aguardando pagamento'}
            {pack.note && ` · ${pack.note}`}
          </li>)}</ul>
        </section>}

        <section className="platform-drawer-section">
          <h3>Histórico</h3>
          {data.history.length === 0 ? <p className="usage-empty">Nada registrado ainda.</p>
            : <ul className="platform-plain-list platform-history">{data.history.map((item, index) => <li key={index}>
              <span title={item.action}>{eventLabel(item.action)}{item.origin === 'platform' && <span className="platform-tag gold">plataforma</span>}</span>
              <small>{item.subject} · {item.actor ?? 'sistema'} · {when.format(new Date(item.created_at))}</small>
            </li>)}</ul>}
        </section>
      </div>}
    </aside>
  </div>
}
