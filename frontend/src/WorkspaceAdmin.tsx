import { Copy, KeyRound, Link2, ShieldCheck, UserPlus } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError, errorMessage } from './api'
import { CompanyCards } from './CompanyCards'
import type { InviteDetails, User, WorkspaceInfo, WorkspaceRole } from './api'

const roles: Record<WorkspaceRole, string> = { admin: 'Administrador', member: 'Membro' }
const inviteStatus = { pending: 'Pendente', accepted: 'Aceito', revoked: 'Cancelado', expired: 'Expirado' }
const actions: Record<string, string> = {
  workspace_created: 'Criou a empresa', 'company.profile': 'Editou a ficha', 'company.profile_deleted': 'Apagou uma ficha', invite_created: 'Gerou convite', invite_revoked: 'Cancelou convite',
  invite_accepted: 'Aceitou convite', member_disabled: 'Suspendeu acesso', member_enabled: 'Reativou acesso',
  external_ai_enabled: 'Liberou IA externa', external_ai_disabled: 'Bloqueou IA externa',
  member_temporary_password: 'Gerou senha temporária',
}
const dateTime = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'short' })
const number = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 0 })
const format = (value: string) => dateTime.format(new Date(value))

export function InvitationView({ token, onAccept, onExit }: {
  token: string; onAccept: (user: User) => void; onExit: () => void;
}) {
  const [details, setDetails] = useState<InviteDetails>()
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    void api.previewInvite(token, controller.signal).then(setDetails).catch(failure => {
      if (!controller.signal.aborted) setError(errorMessage(failure))
    })
    return () => controller.abort()
  }, [token])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      onAccept(await api.acceptInvite(token, name, password))
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  return <main className="login-shell"><section className="login-card">
    <div className="login-heading">
      <h1>{details ? `Entrar em ${details.company}` : 'Convite para o ZaiZai'}</h1>
      {details ? <><p>{details.email} · {roles[details.role]}</p><p>Seus bots vão usar os dados de {details.company}. Se a sua empresa é outra, peça um cadastro próprio.</p></> : !error && <p role="status">Validando convite…</p>}
    </div>
    {error && <p className="feedback" role="alert">{error}</p>}
    {details && <form className="login-form" onSubmit={submit}>
      <label>Seu nome<input autoComplete="name" value={name} maxLength={80} required
        onChange={event => setName(event.target.value)} /></label>
      <label>Crie uma senha<input type="password" autoComplete="new-password" value={password} minLength={12} maxLength={256}
        required onChange={event => setPassword(event.target.value)} /></label>
      <p className="muted">Use pelo menos 12 caracteres.</p>
      <button className="primary full" disabled={busy || !name.trim()}>{busy ? 'Entrando…' : 'Aceitar convite'}</button>
    </form>}
    <button className="text-button" type="button" onClick={onExit}>Voltar ao login</button>
  </section></main>
}

export function WorkspaceAdmin({ user, openPlans, onExpired }: { user: User; openPlans: () => void; onExpired: () => void }) {
  const [workspace, setWorkspace] = useState<WorkspaceInfo>()
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<WorkspaceRole>('member')
  const [link, setLink] = useState('')
  const [expires, setExpires] = useState('')
  const [emailed, setEmailed] = useState(false)
  const [pendingMember, setPendingMember] = useState<string>()
  const [pendingPassword, setPendingPassword] = useState<string>()
  const [temporary, setTemporary] = useState<{ member: string; email: string; password: string; hours: number }>()
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [reload, setReload] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    void api.workspace(controller.signal).then(setWorkspace).catch(failure => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(errorMessage(failure))
    })
    return () => controller.abort()
  }, [onExpired, reload])

  async function run(operation: () => Promise<void>) {
    setBusy(true)
    setError('')
    setMessage('')
    try {
      await operation()
      setWorkspace(await api.workspace())
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  function invite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run(async () => {
      const result = await api.issueInvite(email.trim(), role)
      const url = new URL(location.pathname, location.origin)
      url.hash = new URLSearchParams({ convite: result.token }).toString()
      setLink(url.toString())
      setExpires(result.expires_at)
      setEmailed(result.emailed)
      setEmail('')
    })
  }

  async function copyText(text: string, done: string) {
    if (!navigator.clipboard) return
    try {
      await navigator.clipboard.writeText(text)
      setMessage(done)
    } catch {
      setError('Selecione o texto e copie manualmente.')
    }
  }

  const copyLink = () => copyText(link, 'Link copiado.')

  return <section className="list-page admin-page">
    <h1>{workspace?.name ?? user.company}</h1>
    <p className="page-intro">Ficha, pessoas, plano e segurança</p>
    {error && <div className="feedback" role="alert">{error}
      {!workspace && <button className="text-button" onClick={() => { setError(''); setReload(value => value + 1) }}>Tentar novamente</button>}
    </div>}
    {message && <p className="integration-success" role="status">{message}</p>}
    {!workspace ? !error && <p className="loading" role="status">Carregando a empresa…</p> : <>
      <CompanyCards />
      <div className="admin-top">
        <form className="bot-editor login-form" onSubmit={invite}>
          <h2>Convidar pessoa</h2>
          <p className="muted">Quem aceita entra em {workspace.name} e usa a ficha desta empresa. Um cliente com outra empresa precisa de um cadastro próprio.</p>
          <label>E-mail de trabalho<input type="email" maxLength={254} value={email} required
            onChange={event => setEmail(event.target.value)} /></label>
          <label>Papel<select value={role} onChange={event => setRole(event.target.value === 'admin' ? 'admin' : 'member')}>
            <option value="member">Membro</option><option value="admin">Administrador</option>
          </select></label>
          <button className="primary" disabled={busy}><UserPlus size={17} />Convidar pessoa</button>
          {link && <div className="invite-link">
            <p role="status">{emailed
              ? 'Convite aceito pelo provedor de e-mail. Se não chegar, confira o spam ou envie o link abaixo.'
              : 'O e-mail não foi enviado. Copie o link abaixo e mande para a pessoa.'}</p>
            <label>Link de uso único<input value={link} readOnly onFocus={event => event.target.select()} /></label>
            <p className="muted">Válido até {format(expires)}.</p>
            <button className="secondary" type="button" onClick={() => void copyLink()} disabled={!navigator.clipboard}><Copy size={16} />Copiar link</button>
          </div>}
        </form>
        <div className="bot-editor admin-policy">
          <h2><ShieldCheck size={18} />Política de IA</h2>
          <p>Com a IA externa desativada, a ZaiZai e os demais bots respondem só no modo de demonstração.</p>
          <label className="policy-toggle"><input type="checkbox" checked={workspace.allow_external_ai}
            disabled={busy} onChange={event => {
              const allowed = event.target.checked
              void run(() => api.aiPolicy(allowed))
            }} /> Permitir APIs de IA externas</label>
        </div>
      </div>
      {workspace.plan_limits && <section className="workspace-plan" aria-label="Plano da empresa">
        <h2><ShieldCheck size={18} /> Plano {workspace.plan_limits.label}</h2>
        <p>{number.format(workspace.plan_limits.monthly_credits)} créditos/mês · {workspace.usage?.bots ?? 0} de {workspace.plan_limits.bots} bots · {workspace.usage?.users ?? 0} de {workspace.plan_limits.users ?? '∞'} pessoas · até {workspace.plan_limits.machines} bots navegando ao mesmo tempo</p>
        <p className="muted">Precisa de mais bots, pessoas ou respostas? <button type="button" className="text-button" onClick={openPlans}>Ver planos</button></p>
      </section>}
      <h2 className="section-title">Membros</h2>
      <ul className="item-list">{workspace.members.map(member => <li key={member.id} className="list-item admin-row">
        <div className="item-body"><h2>{member.name}</h2><p>{member.email} · {roles[member.role]}{member.id === user.id ? ' · Você' : ''}</p>
          {!member.enabled && <p>Cadastro suspenso</p>}
          {temporary?.member === member.id && <div className="invite-link temporary-password">
            <label>Senha temporária (aparece só agora)<input value={temporary.password} readOnly onFocus={event => event.target.select()} /></label>
            <p className="muted">Mande para {temporary.email} por um canal seguro. Vale por {temporary.hours} horas e, no primeiro login, a pessoa cria a própria senha.</p>
            <div className="admin-actions">
              <button className="secondary" type="button" disabled={!navigator.clipboard} onClick={() => void copyText(temporary.password, 'Senha copiada.')}><Copy size={16} />Copiar senha</button>
              <button className="text-button" type="button" onClick={() => setTemporary(undefined)}>Esconder</button>
            </div>
          </div>}</div>
        {member.id !== user.id && member.enabled && pendingMember !== member.id && (pendingPassword === member.id ? <div className="admin-actions">
          <button className="secondary" disabled={busy} onClick={() => void run(async () => {
            const result = await api.memberTemporaryPassword(member.id)
            setTemporary({ member: member.id, email: member.email, password: result.password, hours: result.expires_in_hours })
            setPendingPassword(undefined)
          })}>Confirmar nova senha</button>
          <button className="text-button" disabled={busy} onClick={() => setPendingPassword(undefined)}>Voltar</button>
        </div> : <button className="secondary" disabled={busy} title="A senha atual para de valer e a pessoa sai de todos os aparelhos"
          onClick={() => { setPendingPassword(member.id); setPendingMember(undefined) }}><KeyRound size={15} />Senha temporária</button>)}
        {member.id !== user.id && pendingPassword !== member.id && (pendingMember === member.id ? <div className="admin-actions">
          <button className="secondary" disabled={busy} onClick={() => void run(async () => {
            await api.memberAccess(member.id, !member.enabled)
            setPendingMember(undefined)
          })}>Confirmar suspensão</button>
          <button className="text-button" disabled={busy} onClick={() => setPendingMember(undefined)}>Voltar</button>
        </div> : <button className="secondary" disabled={busy} onClick={() => {
          if (member.enabled) setPendingMember(member.id)
          else void run(() => api.memberAccess(member.id, true))
        }}>{member.enabled ? 'Suspender acesso' : 'Reativar acesso'}</button>)}
      </li>)}</ul>
      <h2 className="section-title">Convites recentes</h2>
      {workspace.invitations.length === 0 ? <p className="muted section-empty">Nenhum convite emitido.</p>
        : <ul className="item-list">{workspace.invitations.map(item => <li key={item.id} className="list-item admin-row">
          <Link2 size={18} />
          <div className="item-body"><h2>{item.email}</h2><p>{roles[item.role]} · {inviteStatus[item.status]} · {format(item.expires_at)}</p></div>
          {item.status === 'pending' && <button disabled={busy} className="secondary"
            onClick={() => void run(async () => { await api.revokeInvite(item.id); setLink('') })}>Cancelar convite</button>}
        </li>)}</ul>}
      {user.platform_admin && <><h2 className="section-title">Atividade administrativa</h2>
      {workspace.audit.length === 0 ? <p className="muted section-empty">As mudanças da empresa aparecem aqui.</p>
        : <ul className="item-list">{workspace.audit.map(item => <li key={item.id} className="list-item">
          <div className="item-body"><h2>{actions[item.action] ?? item.action}</h2>
            <p>{item.subject} · {item.actor ?? 'Operação do servidor'} · {format(item.created_at)}</p></div>
        </li>)}</ul>}</>}
    </>}
  </section>
}
