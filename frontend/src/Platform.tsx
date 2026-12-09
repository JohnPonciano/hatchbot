import { Ban, Building2, Coins, Crown, History, RotateCcw, Search, UserCheck, UserX, Users } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { api, ApiError, errorMessage } from './api'
import type { PlatformCompany, PlatformEvent, PlatformOverview, PlatformUser, User } from './api'

const number = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 0 })
const money = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' })
const when = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'short' })
const day = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short' })

type Tab = 'companies' | 'users' | 'audit'

const actions: Record<string, string> = {
  'company.suspended': 'Suspendeu a empresa',
  'company.reactivated': 'Reativou a empresa',
  'company.plan': 'Mudou a franquia',
  'credits.grant': 'Liberou créditos',
  'user.enabled': 'Reativou o usuário',
  'user.disabled': 'Desativou o usuário',
  'user.role': 'Mudou o papel',
  'user.platform_admin': 'Tornou super admin',
  'user.platform_member': 'Tirou o super admin',
}

function Total({ icon, label, value, note }: { icon: ReactNode; label: string; value: string; note?: string }) {
  return <div className="usage-stat">
    <span className="usage-stat-label">{icon}{label}</span>
    <strong>{value}</strong>
    {note && <small>{note}</small>}
  </div>
}

function CompanyRow({ company, run }: { company: PlatformCompany; run: (work: () => Promise<unknown>, done: string) => Promise<void> }) {
  const [plan, setPlan] = useState(String(company.monthly_credits))
  const [grant, setGrant] = useState('')
  const [note, setNote] = useState('')
  const share = company.monthly_credits ? Math.min(1, company.credits_used / company.monthly_credits) : 1
  const suspended = Boolean(company.suspended_at)

  function savePlan(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run(() => api.platformCompany(company.id, { monthly_credits: Number(plan) }), `Franquia de ${company.name} atualizada.`)
  }

  function give(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run(async () => {
      await api.platformGrant(company.id, Number(grant), note.trim())
      setGrant('')
      setNote('')
    }, `Créditos liberados para ${company.name}.`)
  }

  return <li className={`platform-company ${suspended ? 'suspended' : ''}`}>
    <div className="platform-company-head">
      <div>
        <strong>{company.name}</strong>
        <small>{company.is_demo && <span className="platform-tag">demonstração</span>}
          {suspended && <span className="platform-tag danger">suspensa desde {day.format(new Date(company.suspended_at!))}</span>}
          {company.users} {company.users === 1 ? 'pessoa' : 'pessoas'} · {company.bots} bots · desde {day.format(new Date(company.created_at))}
          {company.last_activity ? ` · última atividade ${when.format(new Date(company.last_activity))}` : ' · sem atividade'}</small>
      </div>
      <button className={suspended ? 'secondary' : 'text-button danger-text'} onClick={() => {
        if (!suspended && !window.confirm(`Suspender ${company.name}? Todo mundo dela sai do ZaiZai na hora.`)) return
        void run(() => api.platformCompany(company.id, { suspended: !suspended }), suspended ? `${company.name} reativada.` : `${company.name} suspensa.`)
      }}>{suspended ? <><RotateCcw size={15} /> Reativar</> : <><Ban size={15} /> Suspender</>}</button>
    </div>
    <div className="platform-credits">
      <span>{number.format(company.credits_used)} de {number.format(company.monthly_credits)} créditos no mês
        {company.packs_left > 0 && ` · ${number.format(company.packs_left)} extras`}</span>
      <div className={`meter ${share >= 1 ? 'danger' : share >= 0.8 ? 'warn' : ''}`}><i style={{ width: `${(share * 100).toFixed(1)}%` }} /></div>
    </div>
    <div className="platform-forms">
      <form onSubmit={savePlan}>
        <label>Franquia mensal<input type="number" min={0} max={10000000} value={plan} required onChange={event => setPlan(event.target.value)} /></label>
        <button className="secondary" disabled={plan === String(company.monthly_credits)}>Salvar</button>
      </form>
      <form onSubmit={give}>
        <label>Liberar créditos<input type="number" min={1} max={1000000} value={grant} placeholder="Ex.: 500" required onChange={event => setGrant(event.target.value)} /></label>
        <label>Motivo<input value={note} maxLength={200} placeholder="Ex.: cortesia, suporte" onChange={event => setNote(event.target.value)} /></label>
        <button className="secondary"><Coins size={15} /> Liberar</button>
      </form>
    </div>
  </li>
}

function UserRow({ person, me, run }: { person: PlatformUser; me: User; run: (work: () => Promise<unknown>, done: string) => Promise<void> }) {
  const disabled = Boolean(person.disabled_at)
  const self = person.id === me.id
  return <li className={`list-item platform-user ${disabled ? 'disabled' : ''}`}>
    <div className="platform-user-info">
      <strong>{person.name}{person.platform_admin && <span className="platform-tag gold"><Crown size={11} /> super admin</span>}
        {disabled && <span className="platform-tag danger">desativado</span>}</strong>
      <small>{person.email} · {person.company}{person.suspended_at ? ' (suspensa)' : ''}</small>
      <small>{person.session_until && new Date(person.session_until) > new Date() ? 'Com sessão aberta' : 'Sem sessão aberta'}</small>
    </div>
    <div className="platform-user-actions">
      <select aria-label={`Papel de ${person.name}`} value={person.role}
        onChange={event => void run(() => api.platformUser(person.id, { role: event.target.value === 'admin' ? 'admin' : 'member' }), `Papel de ${person.name} atualizado.`)}>
        <option value="admin">Admin da empresa</option>
        <option value="member">Membro</option>
      </select>
      <button className="text-button" disabled={self} title={self ? 'Peça a outro super admin' : undefined}
        onClick={() => {
          if (!person.platform_admin && !window.confirm(`Tornar ${person.name} super admin? Essa pessoa vai poder gerenciar todas as empresas.`)) return
          void run(() => api.platformUser(person.id, { platform_admin: !person.platform_admin }), 'Acesso de super admin atualizado.')
        }}><Crown size={15} /> {person.platform_admin ? 'Tirar super admin' : 'Tornar super admin'}</button>
      <button className={disabled ? 'secondary' : 'text-button danger-text'} disabled={self}
        onClick={() => void run(() => api.platformUser(person.id, { enabled: disabled }), disabled ? `${person.name} reativado.` : `${person.name} desativado.`)}>
        {disabled ? <><UserCheck size={15} /> Reativar</> : <><UserX size={15} /> Desativar</>}
      </button>
    </div>
  </li>
}

export function PlatformView({ user, onExpired }: { user: User; onExpired: () => void }) {
  const [tab, setTab] = useState<Tab>('companies')
  const [overview, setOverview] = useState<PlatformOverview | null>(null)
  const [people, setPeople] = useState<PlatformUser[] | null>(null)
  const [events, setEvents] = useState<PlatformEvent[] | null>(null)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [version, setVersion] = useState(0)

  const fail = useCallback((failure: unknown) => {
    if (failure instanceof ApiError && failure.status === 401) onExpired()
    else setError(errorMessage(failure))
  }, [onExpired])

  useEffect(() => {
    const controller = new AbortController()
    const signal = controller.signal
    const load = tab === 'companies' ? api.platformOverview(signal).then(setOverview)
      : tab === 'users' ? api.platformUsers(query, signal).then(setPeople)
        : api.platformAudit(signal).then(setEvents)
    load.catch(failure => { if (!signal.aborted) fail(failure) })
    return () => controller.abort()
  }, [tab, query, version, fail])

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

  const totals = overview?.totals
  return <section className="list-page platform-page">
    <h1>Plataforma</h1>
    <p className="page-intro">Todas as empresas e pessoas do ZaiZai. Só super admins veem esta área, e cada ação fica registrada.</p>
    {totals && <div className="usage-stats">
      <Total icon={<Building2 size={15} />} label="Empresas" value={number.format(totals.companies)}
        note={totals.suspended ? `${totals.suspended} suspensa${totals.suspended === 1 ? '' : 's'}` : 'Nenhuma suspensa'} />
      <Total icon={<Users size={15} />} label="Pessoas ativas" value={number.format(totals.users)} note={`${number.format(totals.bots)} bots criados`} />
      <Total icon={<Coins size={15} />} label="Créditos no mês" value={number.format(totals.credits_month)} note="Da franquia de todas as empresas" />
      <Total icon={<Coins size={15} />} label="Créditos extras vendidos" value={money.format(totals.packs_revenue_cents / 100)}
        note={totals.packs_pending ? `${totals.packs_pending} aguardando pagamento` : 'Neste mês'} />
    </div>}
    <div className="platform-tabs" role="tablist">
      {([['companies', 'Empresas', Building2], ['users', 'Usuários', Users], ['audit', 'Registro', History]] as const).map(([key, label, Icon]) =>
        <button key={key} role="tab" aria-selected={tab === key} className={tab === key ? 'active' : ''} onClick={() => { setTab(key); setNotice('') }}>
          <Icon size={15} /> {label}
        </button>)}
    </div>
    {error && <div className="feedback" role="alert">{error}</div>}
    {notice && <p className="integration-success" role="status">{notice}</p>}
    {tab === 'companies' && (!overview ? <p className="loading" role="status">Carregando empresas…</p>
      : <ul className="platform-companies">{overview.companies.map(company =>
        <CompanyRow key={`${company.id}-${company.monthly_credits}`} company={company} run={run} />)}</ul>)}
    {tab === 'users' && <>
      <form className="platform-search" onSubmit={event => { event.preventDefault(); setQuery(filter.trim()) }}>
        <Search size={15} />
        <input aria-label="Buscar usuários" value={filter} placeholder="Buscar por nome, e-mail ou empresa" onChange={event => setFilter(event.target.value)} />
        <button className="secondary">Buscar</button>
      </form>
      {!people ? <p className="loading" role="status">Carregando usuários…</p>
        : people.length === 0 ? <p className="usage-empty">Ninguém encontrado.</p>
          : <ul className="item-list">{people.map(person => <UserRow key={person.id} person={person} me={user} run={run} />)}</ul>}
    </>}
    {tab === 'audit' && (!events ? <p className="loading" role="status">Carregando registro…</p>
      : events.length === 0 ? <p className="usage-empty">Nenhuma ação ainda.</p>
        : <ul className="item-list platform-audit">{events.map(event => <li key={event.id} className="list-item">
          <div><strong>{actions[event.action] ?? event.action}</strong><small>{event.subject}</small></div>
          <small>{event.actor} · {when.format(new Date(event.created_at))}</small>
        </li>)}</ul>)}
  </section>
}
