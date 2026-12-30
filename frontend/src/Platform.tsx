import {
  AlertTriangle, Ban, Building2, Check, Coins, Crown, Download, FileText, History, Inbox, LayoutDashboard, LogIn, LogOut,
  Megaphone, Plus, RotateCcw, Search, Settings2, UserCheck, UserX, Users, X,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError, errorMessage, signupSources } from './api'
import type {
  ApprovedSignup, PlatformAnnouncement, PlatformCompany, PlatformEvent, PlatformMetrics, PlatformOverview, PlatformSettingsView, PlatformSignup,
  PlatformUser, SignupStatus, User,
} from './api'
import { CompanyDrawer } from './PlatformCompany'
import { ErrorsView } from './PlatformErrors'
import { PlatformOrdersView } from './PlatformOrders'
import { PlatformOverviewView } from './PlatformOverview'
import { eventLabel } from './auditLabels'
import { ago, ApprovedNotice, billingLabel, day, downloadCsv, number, when } from './PlatformShared'
import type { Run } from './PlatformShared'

type Tab = 'overview' | 'orders' | 'signups' | 'companies' | 'users' | 'errors' | 'announcements' | 'audit' | 'settings'

const statusNames: Record<SignupStatus, string> = { pending: 'Aguardando', approved: 'Aprovados', rejected: 'Recusados' }

const actionGroups: [string, string][] = [
  ['', 'Todas as ações'], ['signup.', 'Cadastros'], ['company.', 'Empresas'], ['credits.', 'Créditos'],
  ['user.impersonated', 'Entrar como'], ['user.', 'Usuários'], ['announcement.', 'Avisos'],
]

const initiatorNames: Record<string, string> = {
  person: 'pessoa', routine: 'rotina', watch: 'vigia', delegate: 'delegação', system: 'sistema',
}

function CompanyRow({ company, run, open }: { company: PlatformCompany; run: Run; open: () => void }) {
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
        <button type="button" className="link-button platform-company-name" onClick={open}>{company.name}</button>
        <small>{company.plan && <span className="status-pill soon">{company.plan === 'custom' ? 'sob medida' : company.plan}{company.own_key && ' · chave própria'}</span>}{' '}
          {company.is_demo && <span className="platform-tag">demonstração</span>}
          {suspended && <span className="platform-tag danger">suspensa desde {day.format(new Date(company.suspended_at!))}</span>}
          {company.plan_status !== 'active' && <span className={`platform-tag ${company.plan_status === 'trial' ? '' : 'danger'}`}>{billingLabel(company)}</span>}
          {company.users} {company.users === 1 ? 'pessoa' : 'pessoas'} · {company.bots} bots · desde {day.format(new Date(company.created_at))}
          {company.last_activity ? ` · última atividade ${ago(company.last_activity)}` : ' · sem atividade'}</small>
      </div>
      <div className="platform-company-buttons">
        <button className="secondary" onClick={open}><FileText size={15} /> Ficha</button>
        <button className={suspended ? 'secondary' : 'text-button danger-text'} onClick={() => {
          if (!suspended && !window.confirm(`Suspender ${company.name}? Todo mundo dela sai do ZaiZai na hora.`)) return
          void run(() => api.platformCompany(company.id, { suspended: !suspended }), suspended ? `${company.name} reativada.` : `${company.name} suspensa.`)
        }}>{suspended ? <><RotateCcw size={15} /> Reativar</> : <><Ban size={15} /> Suspender</>}</button>
      </div>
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

function UserRow({ person, me, run, impersonate, openCompany }: {
  person: PlatformUser; me: User; run: Run; impersonate: (id: string, name: string) => void; openCompany: (id: string) => void
}) {
  const disabled = Boolean(person.disabled_at)
  const self = person.id === me.id
  const online = Boolean(person.session_until && new Date(person.session_until) > new Date())
  return <li className={`list-item platform-user ${disabled ? 'disabled' : ''}`}>
    <div className="platform-user-info">
      <strong>{person.name}{person.platform_admin && <span className="platform-tag gold"><Crown size={11} /> super admin</span>}
        {disabled && <span className="platform-tag danger">desativado</span>}</strong>
      <small>{person.email} · <button type="button" className="link-button" onClick={() => openCompany(person.company_id)}>{person.company}</button>
        {person.suspended_at ? ' (suspensa)' : ''}</small>
      <small>{online ? <span className="platform-online">conectado</span> : 'sem sessão'} · visto {ago(person.last_seen_at)} · conta desde {day.format(new Date(person.created_at))}</small>
    </div>
    <div className="platform-user-actions">
      <select aria-label={`Papel de ${person.name}`} value={person.role}
        onChange={event => void run(() => api.platformUser(person.id, { role: event.target.value === 'admin' ? 'admin' : 'member' }), `Papel de ${person.name} atualizado.`)}>
        <option value="admin">Admin da empresa</option>
        <option value="member">Membro</option>
      </select>
      {!self && !person.platform_admin && !disabled && !person.suspended_at &&
        <button className="text-button" onClick={() => impersonate(person.id, person.name)}><LogIn size={15} /> Entrar como</button>}
      {!self && online && <button className="text-button" onClick={() => void run(() => api.platformEndUserSessions(person.id), `${person.name} foi desconectado.`)}>
        <LogOut size={15} /> Desconectar</button>}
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

function SignupRow({ signup, run, onApproved }: { signup: PlatformSignup; run: Run; onApproved: (approved: ApprovedSignup) => void }) {
  const [company, setCompany] = useState(signup.company ?? '')
  const source = signupSources[signup.source] ?? signup.source
  const pending = signup.status === 'pending'

  function approve(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run(async () => onApproved(await api.platformApproveSignup(signup.id, company.trim())),
      `Cadastro de ${signup.name} aprovado.`)
  }

  return <li className="list-item platform-signup">
    <div className="platform-user-info">
      <strong>{signup.name}</strong>
      <small>{signup.email}{signup.company ? ` · ${signup.company}` : ' · sem empresa informada'}</small>
      {signup.phone && <small>Telefone: <a href={`tel:${signup.phone.replace(/[^+\d]/g, '')}`}>{signup.phone}</a></small>}
      <small>Conheceu por {source}{signup.source_detail ? ` (${signup.source_detail})` : ''} · pediu {ago(signup.created_at)}</small>
      {!pending && <small>{signup.status === 'approved' ? 'Aprovado' : 'Recusado'}{signup.decided_by ? ` por ${signup.decided_by}` : ''}
        {signup.decided_at ? ` em ${when.format(new Date(signup.decided_at))}` : ''}</small>}
    </div>
    {pending && <form className="platform-signup-actions" onSubmit={approve}>
      <label>Nome do workspace<input value={company} maxLength={100} placeholder={`Empresa de ${signup.name.split(/\s+/)[0]}`}
        onChange={event => setCompany(event.target.value)} /></label>
      <button className="primary"><Check size={15} /> Aprovar</button>
      <button type="button" className="text-button danger-text" onClick={() => {
        if (!window.confirm(`Recusar o pedido de ${signup.name}? A pessoa não é avisada.`)) return
        void run(() => api.platformRejectSignup(signup.id), `Pedido de ${signup.name} recusado.`)
      }}><X size={15} /> Recusar</button>
    </form>}
  </li>
}

function NewCompanyForm({ run, onCreated, onClose }: { run: Run; onCreated: (created: ApprovedSignup) => void; onClose: () => void }) {
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  return <form className="platform-inline-form platform-new-company" onSubmit={event => {
    event.preventDefault()
    void run(async () => { onCreated(await api.platformCreateCompany(name.trim(), email.trim())); onClose() }, `${name.trim()} criada.`)
  }}>
    <label>Nome da empresa<input required maxLength={100} value={name} onChange={event => setName(event.target.value)} /></label>
    <label>E-mail do admin<input type="email" required maxLength={254} value={email} onChange={event => setEmail(event.target.value)} /></label>
    <button className="primary"><Plus size={15} /> Criar e convidar</button>
    <button type="button" className="text-button" onClick={onClose}>Cancelar</button>
  </form>
}

function AnnouncementsView({ list, companies, run }: { list: PlatformAnnouncement[] | null; companies: { id: string; name: string }[]; run: Run }) {
  const [message, setMessage] = useState('')
  const [level, setLevel] = useState<'info' | 'warning'>('info')
  const [company, setCompany] = useState('')
  const [days, setDays] = useState('1')

  return <>
    <form className="platform-announce" onSubmit={event => {
      event.preventDefault()
      void run(async () => {
        await api.platformCreateAnnouncement({ message: message.trim(), level, company_id: company || null, days: Number(days) })
        setMessage('')
      }, 'Aviso publicado.')
    }}>
      <label>Mensagem<textarea required maxLength={280} rows={2} value={message} placeholder="Ex.: Manutenção hoje às 22h, o ZaiZai fica fora do ar por 10 minutos."
        onChange={event => setMessage(event.target.value)} /></label>
      <div className="platform-announce-row">
        <label>Tipo<select value={level} onChange={event => setLevel(event.target.value === 'warning' ? 'warning' : 'info')}>
          <option value="info">Informação</option><option value="warning">Alerta</option></select></label>
        <label>Para<select value={company} onChange={event => setCompany(event.target.value)}>
          <option value="">Todo mundo</option>{companies.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        <label>Duração<select value={days} onChange={event => setDays(event.target.value)}>
          <option value="1">1 dia</option><option value="3">3 dias</option><option value="7">7 dias</option><option value="30">30 dias</option><option value="0">Até eu encerrar</option></select></label>
        <button className="primary" disabled={!message.trim()}><Megaphone size={15} /> Publicar</button>
      </div>
      <small className="platform-hint">O aviso aparece no topo do ZaiZai para as pessoas escolhidas, que podem dispensá-lo. Ele some sozinho no fim da duração: não deixe aviso de manutenção no ar sem manutenção.</small>
    </form>
    {!list ? <p className="loading" role="status">Carregando avisos…</p>
      : list.length === 0 ? <p className="usage-empty">Nenhum aviso publicado.</p>
        : <ul className="item-list">{list.map(item => <li key={item.id} className={`list-item platform-announcement ${item.live ? '' : 'ended'}`}>
          <div className="platform-user-info">
            <strong>{item.level === 'warning' && <AlertTriangle size={14} aria-label="Alerta" />} {item.message}</strong>
            <small>{item.company ?? 'Todo mundo'} · por {item.created_by ?? '—'} · {when.format(new Date(item.created_at))}
              {item.ends_at ? ` · ${item.live ? 'até' : 'encerrado em'} ${when.format(new Date(item.ends_at))}` : ' · sem prazo'}</small>
          </div>
          {item.live ? <button className="text-button danger-text" onClick={() => void run(() => api.platformEndAnnouncement(item.id), 'Aviso encerrado.')}>
            <X size={15} /> Encerrar</button> : <span className="platform-tag">encerrado</span>}
        </li>)}</ul>}
  </>
}

type DefaultAgentView = { agent: 'opencode' | 'qwen'; configured: 'opencode' | 'qwen' | null; environment: 'opencode' | 'qwen' | null }
type ModelEntry = { value: string | null; configured: string | null; environment: string | null }
type ModelsView = {
  models: Record<'chat_rapido' | 'chat_equilibrado' | 'chat_avancado' | 'voice_model' | 'image_model' | 'video_model', ModelEntry>
  coding: { provider: string; configured_provider: string | null; model: string | null; configured_model: string | null; environment_model: string | null }
  chat: { provider: string; configured_provider: string | null }
}
type CatalogModel = { id: string; source: string; categories: string[] }

function DefaultAgentSetting({ run, fail }: { run: Run; fail: (failure: unknown) => void }) {
  const [view, setView] = useState<DefaultAgentView | null>(null)
  const [agent, setAgent] = useState<'opencode' | 'qwen'>('opencode')
  const [models, setModels] = useState<ModelsView | null>(null)
  const [catalog, setCatalog] = useState<CatalogModel[]>([])
  const [form, setForm] = useState({
    chat_rapido: '', chat_equilibrado: '', chat_avancado: '', voice_model: '',
    image_model: '', video_model: '', chat_provider: 'server', coding_provider: 'server', coding_model: '',
  })
  const [settings, setSettings] = useState<PlatformSettingsView | null>(null)
  const [controls, setControls] = useState({
    signup_requests: '', registration: '', voice_enabled: '', workstation_enabled: '',
    email_provider: '', mail_from: '', public_url: '',
    voice_max_seconds: '', voice_call_max_minutes: '', workstation_job_timeout: '',
    llm_timeout: '', credit_unit_usd: '', daily_cost_alert_usd: '',
  })

  useEffect(() => {
    const controller = new AbortController()
    void Promise.all([
      api.platformDefaultAgent(controller.signal),
      api.platformModels(controller.signal),
      api.platformModelCatalog(controller.signal).catch(() => ({ models: [], sources: {}, cached: false })),
      api.platformSettings(controller.signal).catch(() => null),
    ]).then(([next, modelView, catalogView, settingsView]) => {
      if (controller.signal.aborted) return
      setView(next)
      setAgent(next.agent)
      setModels(modelView)
      setCatalog(catalogView.models)
      setForm({
        chat_rapido: modelView.models.chat_rapido.configured ?? '',
        chat_equilibrado: modelView.models.chat_equilibrado.configured ?? '',
        chat_avancado: modelView.models.chat_avancado.configured ?? '',
        voice_model: modelView.models.voice_model.configured ?? '',
        image_model: modelView.models.image_model.configured ?? '',
        video_model: modelView.models.video_model.configured ?? '',
        chat_provider: modelView.chat.provider,
        coding_provider: modelView.coding.provider,
        coding_model: modelView.coding.configured_model ?? '',
      })
      if (settingsView) {
        setSettings(settingsView)
        const triState = (entry?: { configured: boolean | null }) => entry?.configured === null || entry?.configured === undefined ? '' : entry.configured ? '1' : '0'
        setControls({
          signup_requests: triState(settingsView.features.signup_requests),
          registration: triState(settingsView.features.registration),
          voice_enabled: triState(settingsView.features.voice),
          workstation_enabled: triState(settingsView.features.workstation),
          email_provider: settingsView.mail.configured_provider ?? '',
          mail_from: settingsView.mail.configured_from ?? '',
          public_url: settingsView.mail.configured_public_url ?? '',
          voice_max_seconds: settingsView.limits.voice_max_seconds.configured?.toString() ?? '',
          voice_call_max_minutes: settingsView.limits.voice_call_max_minutes.configured?.toString() ?? '',
          workstation_job_timeout: settingsView.limits.workstation_job_timeout.configured?.toString() ?? '',
          llm_timeout: settingsView.limits.llm_timeout.configured?.toString() ?? '',
          credit_unit_usd: settingsView.limits.credit_unit_usd.configured ?? '',
          daily_cost_alert_usd: settingsView.limits.daily_cost_alert_usd.configured ?? '',
        })
      }
    }).catch(failure => { if (!controller.signal.aborted) fail(failure) })
    return () => controller.abort()
  }, [fail])

  function apply(next: 'opencode' | 'qwen' | null) {
    void run(async () => {
      const updated = await api.updatePlatformDefaultAgent(next)
      setView(updated)
      setAgent(updated.agent)
    }, next ? `Agente padrão dos bots: ${next === 'opencode' ? 'OpenCode' : 'Qwen Code'}.` : 'Agente padrão voltou ao valor do servidor.')
  }

  function saveModels(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const empty = (value: string) => value.trim() || null
    void run(async () => {
      const updated = await api.updatePlatformModels({
        chat_rapido: empty(form.chat_rapido), chat_equilibrado: empty(form.chat_equilibrado),
        chat_avancado: empty(form.chat_avancado), voice_model: empty(form.voice_model),
        image_model: empty(form.image_model), video_model: empty(form.video_model),
        chat_provider: form.chat_provider as 'server' | 'opencode',
        coding_provider: form.coding_provider as 'server' | 'opencode',
        coding_model: empty(form.coding_model),
      })
      setModels(updated)
    }, 'Modelos padrão atualizados para todas as empresas.')
  }

  function saveControls(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const tri = (value: string) => value === '' ? null : value === '1'
    const num = (value: string) => value.trim() === '' ? null : Number(value)
    void run(async () => {
      const updated = await api.updatePlatformSettings({
        signup_requests: tri(controls.signup_requests), registration: tri(controls.registration),
        voice_enabled: tri(controls.voice_enabled), workstation_enabled: tri(controls.workstation_enabled),
        email_provider: (controls.email_provider || null) as 'auto' | 'sendgrid' | 'smtp' | 'off' | null,
        mail_from: controls.mail_from.trim() || null, public_url: controls.public_url.trim() || null,
        voice_max_seconds: num(controls.voice_max_seconds),
        voice_call_max_minutes: num(controls.voice_call_max_minutes),
        workstation_job_timeout: num(controls.workstation_job_timeout),
        llm_timeout: num(controls.llm_timeout), credit_unit_usd: num(controls.credit_unit_usd),
        daily_cost_alert_usd: num(controls.daily_cost_alert_usd),
      })
      setSettings(updated)
    }, 'Configurações da plataforma atualizadas.')
  }

  function triSelect(label: string, field: keyof typeof controls, hint: string) {
    return <label>{label}<select value={controls[field]}
      onChange={event => setControls(c => ({ ...c, [field]: event.target.value }))}>
      <option value="">Usar o do servidor/ambiente</option>
      <option value="1">Ligado</option>
      <option value="0">Desligado</option>
    </select><small>{hint}</small></label>
  }

  function numberField(label: string, field: keyof typeof controls, hint: string, step?: string) {
    return <label>{label}<input type="number" min="0" step={step ?? '1'} value={controls[field]}
      onChange={event => setControls(c => ({ ...c, [field]: event.target.value }))} /><small>{hint}</small></label>
  }

  function options(category: string, current: string) {
    const ids = [...new Set(catalog.filter(item => item.categories.includes(category)).map(item => item.id))]
    if (current && !ids.includes(current)) ids.unshift(current)
    return ids
  }

  function modelSelect(label: string, field: keyof typeof form, category: string, hint: string) {
    const current = form[field]
    return <label>{label}<select value={current} onChange={event => setForm(f => ({ ...f, [field]: event.target.value }))}>
      <option value="">Usar o do servidor/ambiente</option>
      {options(category, current).map(id => <option key={id} value={id}>{id}</option>)}
    </select><small>{hint}</small></label>
  }

  return <>
    <section className="platform-drawer-section">
      <h3>Agente padrão dos bots</h3>
      {!view ? <p className="loading" role="status">Carregando…</p> : <>
        <p>Vale para máquina nova e para a pasta de trabalho padrão de todos os bots.
          Bot com máquina configurada explicitamente mantém o agente que foi escolhido nela.</p>
        <form className="platform-inline-form" onSubmit={event => { event.preventDefault(); apply(agent) }}>
          <label>Agente padrão<select value={agent} onChange={event => setAgent(event.target.value as 'opencode' | 'qwen')}>
            <option value="opencode">OpenCode</option>
            <option value="qwen">Qwen Code</option>
          </select></label>
          <button className="secondary">Salvar para todas as empresas</button>
          {view.configured && <button type="button" className="text-button" onClick={() => apply(null)}>
            Voltar ao padrão do servidor{view.environment ? ` (${view.environment === 'opencode' ? 'OpenCode' : 'Qwen Code'})` : ''}</button>}
        </form>
        <p className="muted">Agora: <strong>{view.agent === 'opencode' ? 'OpenCode' : 'Qwen Code'}</strong>
          {view.configured ? ' (definido aqui)' : view.environment ? ' (definido no servidor)' : ' (padrão do app)'}.</p>
      </>}
    </section>

    <section className="platform-drawer-section">
      <h3>Modelos padrão da plataforma</h3>
      {!models ? <p className="loading" role="status">Carregando modelos…</p> : <>
        <p>Lista montada a partir das APIs configuradas no servidor. Vazio volta ao valor do
          ambiente. Os níveis de chat valem para quem usa a IA do servidor (sem chave própria em Integrações).</p>
        <form className="platform-inline-form platform-fields" onSubmit={saveModels}>
          <label>Provedor do chat<select value={form.chat_provider}
            onChange={event => setForm(f => ({ ...f, chat_provider: event.target.value }))}>
            <option value="server">Servidor (LLM atual)</option>
            <option value="opencode">OpenCode (inferência — chave paga/Go no ambiente)</option>
          </select><small>Modelos free do OpenCode só rodam dentro do app OpenCode. Imagem, vídeo e voz
            continuam no servidor. Com Go contratado, aponte OPENCODE_CHAT_BASE_URL para a
            inferência Go no ambiente.</small></label>
          {modelSelect('Chat · rápido', 'chat_rapido', 'chat', `Agora: ${models.models.chat_rapido.value ?? '—'}`)}
          {modelSelect('Chat · equilibrado', 'chat_equilibrado', 'chat', `Agora: ${models.models.chat_equilibrado.value ?? '—'}`)}
          {modelSelect('Chat · avançado', 'chat_avancado', 'chat', `Agora: ${models.models.chat_avancado.value ?? '—'}`)}
          <label>Provedor de codificação<select value={form.coding_provider}
            onChange={event => setForm(f => ({ ...f, coding_provider: event.target.value }))}>
            <option value="server">Servidor (LLM atual)</option>
            <option value="opencode">OpenCode (inferência)</option>
          </select><small>Chave dedicada continua no ambiente do servidor.</small></label>
          {modelSelect('Modelo de codificação', 'coding_model', 'coder', `Agora: ${models.coding.model ?? '—'}`)}
          {modelSelect('Voz (transcrição e ligação)', 'voice_model', 'voice', `Agora: ${models.models.voice_model.value ?? '—'}`)}
          {modelSelect('Geração/edição de imagem', 'image_model', 'image', `Agora: ${models.models.image_model.value ?? '—'}`)}
          {modelSelect('Geração de vídeo', 'video_model', 'video', `Agora: ${models.models.video_model.value ?? '—'}`)}
          <button className="secondary">Salvar modelos para todas as empresas</button>
        </form>
      </>}
    </section>

    <section className="platform-drawer-section">
      <h3>Acesso, e-mail, voz e limites</h3>
      {!settings ? <p className="loading" role="status">Carregando configurações…</p> : <>
        <p>Vazio volta ao valor do ambiente do servidor. Chaves e senhas continuam só no
          ambiente — aqui ficam apenas escolhas e limites.</p>
        <form className="platform-inline-form platform-fields" onSubmit={saveControls}>
          {triSelect('Pedido de acesso pelo site', 'signup_requests', `Agora: ${settings.features.signup_requests.value ? 'ligado' : 'desligado'}`)}
          {triSelect('Cadastro automático por e-mail', 'registration', `Agora: ${settings.features.registration.value ? 'ligado' : 'desligado'}`)}
          <label>Provedor de e-mail<select value={controls.email_provider}
            onChange={event => setControls(c => ({ ...c, email_provider: event.target.value }))}>
            <option value="">Automático do servidor</option>
            <option value="sendgrid">SendGrid (DOT_SENDGRID_API_KEY)</option>
            <option value="smtp">SMTP (DOT_SMTP_*)</option>
            <option value="off">Desligado</option>
          </select><small>Estado atual: {settings.mail.provider
            ? `${settings.mail.provider} configurado`
            : `pendente — ${settings.mail.issue ?? 'configure no servidor'}`}</small></label>
          <label>Remetente verificado<input type="email" maxLength={254} value={controls.mail_from} placeholder={settings.mail.mail_from ?? 'noreply@seudominio.com'}
            onChange={event => setControls(c => ({ ...c, mail_from: event.target.value }))} /><small>Vazio usa DOT_MAIL_FROM/DOT_SMTP_FROM.</small></label>
          <label>URL pública do app<input type="url" maxLength={300} value={controls.public_url} placeholder={settings.mail.public_url ?? 'https://seudominio.com'}
            onChange={event => setControls(c => ({ ...c, public_url: event.target.value }))} /><small>Usada nos links de convite e recuperação.</small></label>
          {triSelect('Voz (mensagens e ligações)', 'voice_enabled', `Agora: ${settings.features.voice.value ? 'ligado' : 'desligado'}`)}
          {numberField('Máx. por mensagem de voz (seg)', 'voice_max_seconds', `Agora: ${settings.limits.voice_max_seconds.value}`)}
          {numberField('Máx. por ligação (min)', 'voice_call_max_minutes', `Agora: ${settings.limits.voice_call_max_minutes.value}`)}
          {triSelect('Máquina de desenvolvimento dos bots', 'workstation_enabled', `Agora: ${settings.features.workstation.value ? 'ligado' : 'desligado'}`)}
          {numberField('Timeout do agente de código (seg)', 'workstation_job_timeout', `Agora: ${settings.limits.workstation_job_timeout.value}`)}
          {numberField('Timeout da IA do servidor (seg)', 'llm_timeout', `Agora: ${settings.limits.llm_timeout.value}`, '0.1')}
          {numberField('Custo por crédito (US$)', 'credit_unit_usd', `Agora: ${settings.limits.credit_unit_usd.value}`, '0.0001')}
          {numberField('Avisar quando uma empresa passar de (US$ por dia)', 'daily_cost_alert_usd', `Agora: ${settings.limits.daily_cost_alert_usd.value}. 0 desliga o aviso`, '0.1')}
          <button className="secondary">Salvar configurações para todas as empresas</button>
        </form>
      </>}
    </section>
  </>
}

export function PlatformView({ user, onExpired }: { user: User; onExpired: () => void }) {
  const [tab, setTab] = useState<Tab>('overview')
  const [metrics, setMetrics] = useState<PlatformMetrics | null>(null)
  const [overview, setOverview] = useState<PlatformOverview | null>(null)
  const [people, setPeople] = useState<PlatformUser[] | null>(null)
  const [events, setEvents] = useState<PlatformEvent[] | null>(null)
  const [signups, setSignups] = useState<PlatformSignup[] | null>(null)
  const [notices, setNotices] = useState<PlatformAnnouncement[] | null>(null)
  const [signupStatus, setSignupStatus] = useState<SignupStatus>('pending')
  const [approved, setApproved] = useState<ApprovedSignup | null>(null)
  const [creating, setCreating] = useState(false)
  const [drawer, setDrawer] = useState<string | null>(null)
  const [errorCompany, setErrorCompany] = useState('')
  const [companyFilter, setCompanyFilter] = useState('')
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('')
  const [auditQuery, setAuditQuery] = useState('')
  const [auditText, setAuditText] = useState('')
  const [auditAction, setAuditAction] = useState('')
  const [auditInitiator, setAuditInitiator] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [version, setVersion] = useState(0)

  const fail = useCallback((failure: unknown) => {
    if (failure instanceof ApiError && failure.status === 401) onExpired()
    else setError(errorMessage(failure))
  }, [onExpired])

  // A lista de empresas serve de base para filtros, avisos e a contagem de cadastros.
  useEffect(() => {
    const controller = new AbortController()
    api.platformOverview(controller.signal).then(setOverview).catch(failure => { if (!controller.signal.aborted) fail(failure) })
    return () => controller.abort()
  }, [version, fail])

  useEffect(() => {
    if (tab === 'companies' || tab === 'errors') return
    const controller = new AbortController()
    const signal = controller.signal
    const load = tab === 'overview' ? api.platformMetrics(signal).then(setMetrics)
      : tab === 'signups' ? api.platformSignups(signupStatus, signal).then(setSignups)
        : tab === 'users' ? api.platformUsers(query, signal).then(setPeople)
          : tab === 'announcements' ? api.platformAnnouncements(signal).then(setNotices)
            : api.platformAudit({ q: auditQuery, action: auditAction, initiator: auditInitiator }, signal).then(setEvents)
    load.catch(failure => { if (!signal.aborted) fail(failure) })
    return () => controller.abort()
  }, [tab, query, signupStatus, auditQuery, auditAction, auditInitiator, version, fail])

  const run = useCallback<Run>(async (work, done) => {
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

  const impersonate = useCallback((id: string, name: string) => {
    if (!window.confirm(`Entrar como ${name}? Você vai ver o ZaiZai exatamente como essa pessoa por até 1 hora. Fica registrado.`)) return
    void run(async () => {
      await api.platformImpersonate(id)
      window.location.assign('/')
    }, `Entrando como ${name}…`)
  }, [run])

  const companies = useMemo(() => (overview?.companies ?? []).map(item => ({ id: item.id, name: item.name }))
    .sort((a, b) => a.name.localeCompare(b.name, 'pt-BR')), [overview])
  const shownCompanies = useMemo(() => {
    const term = companyFilter.trim().toLowerCase()
    return (overview?.companies ?? []).filter(item => !term || item.name.toLowerCase().includes(term))
  }, [overview, companyFilter])
  const pending = overview?.totals.signups_pending ?? 0

  const tabs: [Tab, string, typeof Building2][] = [
    ['overview', 'Visão geral', LayoutDashboard], ['signups', 'Cadastros', Inbox], ['companies', 'Empresas', Building2], ['orders', 'Pedidos', Coins],
    ['users', 'Usuários', Users], ['errors', 'Erros', AlertTriangle], ['announcements', 'Avisos', Megaphone], ['audit', 'Registro', History], ['settings', 'Configurações', Settings2],
  ]

  return <section className="list-page platform-page">
    <h1>Plataforma</h1>
    <p className="page-intro">Todas as empresas e pessoas do ZaiZai. Só super admins veem esta área, e cada ação fica registrada.</p>
    <div className="platform-tabs" role="tablist">
      {tabs.map(([key, label, Icon]) =>
        <button key={key} role="tab" aria-selected={tab === key} className={tab === key ? 'active' : ''} onClick={() => { setTab(key); setNotice(''); setError('') }}>
          <Icon size={15} /> {label}
          {key === 'signups' && pending > 0 && <span className="platform-count">{pending}</span>}
        </button>)}
    </div>
    {error && <div className="feedback" role="alert">{error}</div>}
    {notice && <p className="integration-success" role="status">{notice}</p>}
    {approved && <ApprovedNotice approved={approved} onClose={() => setApproved(null)} />}

    {tab === 'overview' && (!metrics ? <p className="loading" role="status">Carregando métricas…</p>
      : <PlatformOverviewView data={metrics} openCompany={setDrawer} openSignups={() => setTab('signups')} />)}

    {tab === 'signups' && <>
      <div className="platform-filter" role="group" aria-label="Situação dos pedidos">
        {(Object.keys(statusNames) as SignupStatus[]).map(key =>
          <button key={key} type="button" className={signupStatus === key ? 'secondary active' : 'text-button'}
            aria-pressed={signupStatus === key} onClick={() => { setSignups(null); setSignupStatus(key) }}>{statusNames[key]}</button>)}
        {signups && signups.length > 0 && <button type="button" className="text-button platform-push" onClick={() => downloadCsv('cadastros',
          ['Pedido em', 'Nome', 'E-mail', 'Telefone', 'Empresa', 'Como conheceu', 'Detalhe', 'Situação'],
          signups.map(row => [when.format(new Date(row.created_at)), row.name, row.email, row.phone, row.company, signupSources[row.source] ?? row.source, row.source_detail, statusNames[row.status]]))}>
          <Download size={15} /> Exportar CSV</button>}
      </div>
      {!signups ? <p className="loading" role="status">Carregando pedidos…</p>
        : signups.length === 0 ? <p className="usage-empty">{signupStatus === 'pending' ? 'Nenhum pedido esperando avaliação.' : 'Nenhum pedido aqui.'}</p>
          : <ul className="item-list">{signups.map(signup =>
            <SignupRow key={signup.id} signup={signup} run={run} onApproved={setApproved} />)}</ul>}
    </>}

    {tab === 'orders' && <PlatformOrdersView run={run} />}
    {tab === 'companies' && <>
      <div className="platform-toolbar">
        <div className="platform-search"><Search size={15} />
          <input aria-label="Filtrar empresas" value={companyFilter} placeholder="Filtrar por nome" onChange={event => setCompanyFilter(event.target.value)} /></div>
        <button className="secondary" onClick={() => setCreating(value => !value)}><Plus size={15} /> Nova empresa</button>
        {overview && <button className="text-button" onClick={() => downloadCsv('empresas',
          ['Empresa', 'Criada em', 'Pessoas', 'Bots', 'Franquia', 'Créditos no mês', 'Extras', 'Última atividade', 'Suspensa', 'Demonstração'],
          overview.companies.map(row => [row.name, day.format(new Date(row.created_at)), row.users, row.bots, row.monthly_credits, Math.round(row.credits_used),
            Math.round(row.packs_left), row.last_activity ? when.format(new Date(row.last_activity)) : '', row.suspended_at ? 'sim' : 'não', row.is_demo ? 'sim' : 'não']))}>
          <Download size={15} /> Exportar CSV</button>}
      </div>
      {creating && <NewCompanyForm run={run} onCreated={setApproved} onClose={() => setCreating(false)} />}
      {!overview ? <p className="loading" role="status">Carregando empresas…</p>
        : shownCompanies.length === 0 ? <p className="usage-empty">Nenhuma empresa encontrada.</p>
          : <ul className="platform-companies">{shownCompanies.map(company =>
            <CompanyRow key={`${company.id}-${company.monthly_credits}`} company={company} run={run} open={() => setDrawer(company.id)} />)}</ul>}
    </>}

    {tab === 'users' && <>
      <div className="platform-toolbar">
        <form className="platform-search" onSubmit={event => { event.preventDefault(); setQuery(filter.trim()) }}>
          <Search size={15} />
          <input aria-label="Buscar usuários" value={filter} placeholder="Buscar por nome, e-mail ou empresa" onChange={event => setFilter(event.target.value)} />
          <button className="secondary">Buscar</button>
        </form>
        {people && people.length > 0 && <button className="text-button" onClick={() => downloadCsv('usuarios',
          ['Nome', 'E-mail', 'Empresa', 'Papel', 'Super admin', 'Ativo', 'Conta desde', 'Visto por último'],
          people.map(row => [row.name, row.email, row.company, row.role, row.platform_admin ? 'sim' : 'não', row.disabled_at ? 'não' : 'sim',
            day.format(new Date(row.created_at)), row.last_seen_at ? when.format(new Date(row.last_seen_at)) : 'nunca']))}>
          <Download size={15} /> Exportar CSV</button>}
      </div>
      {!people ? <p className="loading" role="status">Carregando usuários…</p>
        : people.length === 0 ? <p className="usage-empty">Ninguém encontrado.</p>
          : <ul className="item-list">{people.map(person =>
            <UserRow key={person.id} person={person} me={user} run={run} impersonate={impersonate} openCompany={setDrawer} />)}</ul>}
    </>}

    {tab === 'errors' && <ErrorsView companies={companies} company={errorCompany} setCompany={setErrorCompany} openCompany={setDrawer} fail={fail} />}

    {tab === 'announcements' && <AnnouncementsView list={notices} companies={companies} run={run} />}

    {tab === 'settings' && <DefaultAgentSetting run={run} fail={fail} />}

    {tab === 'audit' && <>
      <div className="platform-toolbar">
        <form className="platform-search" onSubmit={event => { event.preventDefault(); setAuditQuery(auditText.trim()) }}>
          <Search size={15} />
          <input aria-label="Buscar no registro" value={auditText} placeholder="Buscar por pessoa, empresa ou detalhe" onChange={event => setAuditText(event.target.value)} />
          <button className="secondary">Buscar</button>
        </form>
        <select aria-label="Tipo de ação" value={auditAction} onChange={event => setAuditAction(event.target.value)}>
          {actionGroups.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <select aria-label="Quem iniciou" value={auditInitiator} onChange={event => setAuditInitiator(event.target.value)}>
          <option value="">Quem iniciou: todos</option>
          <option value="person">Uma pessoa</option>
          <option value="nobody">Ninguém assistindo</option>
        </select>
        {events && events.length > 0 && <button className="text-button" onClick={() => downloadCsv('registro',
          ['Quando', 'Quem', 'Ação', 'Empresa', 'Detalhe'],
          events.map(row => [when.format(new Date(row.created_at)), row.actor, eventLabel(row.action), row.company, row.subject]))}>
          <Download size={15} /> Exportar CSV</button>}
      </div>
      {!events ? <p className="loading" role="status">Carregando registro…</p>
        : events.length === 0 ? <p className="usage-empty">Nenhuma ação encontrada.</p>
          : <ul className="item-list platform-audit">{events.map(event => <li key={event.id} className="list-item">
            <div><strong title={event.action}>{eventLabel(event.action)}</strong><small>{event.subject}{event.company && !event.subject.includes(event.company) ? ` · ${event.company}` : ''}</small></div>
            <small>{event.actor} · {when.format(new Date(event.created_at))}{event.initiator_kind && event.initiator_kind !== 'person' ? ` · por ${initiatorNames[event.initiator_kind] ?? event.initiator_kind}` : ''}</small>
          </li>)}</ul>}
    </>}

    {drawer && <CompanyDrawer companyId={drawer} me={user} version={version} run={run} fail={fail}
      onClose={() => setDrawer(null)} onImpersonate={impersonate}
      onShowErrors={id => { setDrawer(null); setErrorCompany(id); setTab('errors') }} />}
  </section>
}
