import { ArrowRight, Building2, CheckCircle2, Mail } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { api, errorMessage, signupSources } from './api'
import type { SignupSource, User } from './api'

export type SignupMode = 'local' | 'access' | 'email' | 'invite'

export function AuthModes({ mode, change, pending }: {
  mode: 'login' | 'signup'; change: () => void; pending?: boolean;
}) {
  return <nav className="auth-modes" aria-label="Acesso">
    <button type="button" aria-current={mode === 'login' ? 'page' : undefined}
      onClick={mode === 'signup' ? change : undefined}>Entrar</button>
    <button type="button" aria-current={mode === 'signup' ? 'page' : undefined}
      disabled={pending} onClick={mode === 'login' ? change : undefined}>Cadastrar</button>
  </nav>
}

function RegistrationCard({ title, children, onExit, icon }: {
  title: string; children: ReactNode; onExit: () => void; icon: ReactNode;
}) {
  return <main className="login-shell"><section className="login-card registration-card">
    <div className="brand"><span className="dot-mark">{icon}</span><strong>ZaiZai</strong></div>
    <AuthModes mode="signup" change={onExit} />
    <div className="login-heading"><h1>{title}</h1></div>
    {children}
  </section></main>
}

export function InviteOnlyRegistration({ onExit }: { onExit: () => void }) {
  return <RegistrationCard title="Cadastro por convite" icon={<Mail size={21} />} onExit={onExit}>
    <p className="registration-intro">Peça um convite a quem administra o ZaiZai na sua empresa. Abra o link do convite para escolher seu nome e criar sua senha.</p>
  </RegistrationCard>
}

export function RequestAccess({ onExit }: { onExit: () => void }) {
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [phone, setPhone] = useState('')
  const [company, setCompany] = useState('')
  const [source, setSource] = useState<SignupSource | ''>('')
  const [detail, setDetail] = useState('')
  const [sent, setSent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const askDetail = source === 'indicacao' || source === 'outro' || source === 'evento'

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!source) return
    setError('')
    setBusy(true)
    try {
      await api.requestAccess({
        email: email.trim(), name: name.trim(), phone: phone.trim(), company: company.trim(), source,
        source_detail: askDetail ? detail.trim() : '',
      })
      setSent(true)
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  return <RegistrationCard title={sent ? 'Pedido recebido' : 'Peça seu acesso'}
    icon={sent ? <CheckCircle2 size={21} /> : <Building2 size={21} />} onExit={onExit}>
    {sent ? <div className="registration-status" role="status">
      <p>Obrigado, {name.trim().split(/\s+/)[0]}! Nossa equipe vai avaliar o pedido e mandar o convite para <strong>{email.trim()}</strong>.</p>
      <p>Se o endereço estiver disponível, você receberá um e-mail confirmando o recebimento. Quando o convite chegar, abra o link para criar sua senha.</p>
      <button className="secondary" type="button" onClick={onExit}>Voltar para o login</button>
    </div> : <form className="login-form" onSubmit={submit}>
      <p className="registration-intro">O ZaiZai está em acesso antecipado. Conte um pouco sobre você e liberamos seu acesso.</p>
      <label>E-mail<input type="email" autoComplete="email" maxLength={254} required value={email}
        onChange={event => setEmail(event.target.value)} disabled={busy} /></label>
      <label>Seu nome<input autoComplete="name" maxLength={80} required value={name}
        onChange={event => setName(event.target.value)} disabled={busy} /></label>
      <label>Telefone com DDD<input type="tel" autoComplete="tel" inputMode="tel" minLength={8} maxLength={25}
        placeholder="(11) 99999-9999" required value={phone}
        onChange={event => setPhone(event.target.value)} disabled={busy} /></label>
      <label><span>Nome da empresa <small>(opcional)</small></span><input autoComplete="organization" maxLength={100} value={company}
        onChange={event => setCompany(event.target.value)} disabled={busy} /></label>
      <label>Como conheceu o ZaiZai?<select required value={source} disabled={busy}
        onChange={event => setSource(event.target.value as SignupSource | '')}>
        <option value="" disabled>Escolha uma opção</option>
        {Object.entries(signupSources).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>
      {askDetail && <label><span>{source === 'indicacao' ? 'Quem indicou?' : source === 'evento' ? 'Qual evento?' : 'Conte onde'} <small>(opcional)</small></span>
        <input maxLength={200} value={detail} onChange={event => setDetail(event.target.value)} disabled={busy} /></label>}
      {error && <p className="feedback" role="alert">{error}</p>}
      <button className="primary full" disabled={busy || !email.trim() || !name.trim() || !phone.trim() || !source}>
        {busy ? 'Enviando…' : 'Pedir acesso'} <ArrowRight size={16} />
      </button>
    </form>}
  </RegistrationCard>
}

export function RequestPasswordRecovery({ onExit }: { onExit: () => void }) {
  const [email, setEmail] = useState('')
  const [sent, setSent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await api.requestPasswordReset(email.trim())
      setSent(true)
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  return <RegistrationCard title={sent ? 'Confira seu e-mail' : 'Recuperar senha'} icon={<Mail size={21} />} onExit={onExit}>
    {sent ? <div className="registration-status" role="status">
      <p>Se <strong>{email.trim()}</strong> tiver uma conta ativa, enviaremos um link para criar uma nova senha.</p>
      <p>O link vale por 30 minutos. Confira também a pasta de spam.</p>
      <button className="secondary" type="button" onClick={onExit}>Voltar para o login</button>
    </div> : <form className="login-form" onSubmit={submit}>
      <p className="registration-intro">Informe o e-mail da sua conta para receber um link de recuperação.</p>
      <label>E-mail<input type="email" autoComplete="email" maxLength={254} required value={email}
        onChange={event => setEmail(event.target.value)} disabled={busy} /></label>
      {error && <p className="feedback" role="alert">{error}</p>}
      <button className="primary full" disabled={busy || !email.trim()}>{busy ? 'Enviando…' : 'Enviar link'} <ArrowRight size={16} /></button>
    </form>}
  </RegistrationCard>
}

export function ResetPassword({ token, onDone, onExit }: {
  token: string; onDone: () => void; onExit: () => void;
}) {
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (password !== confirm) { setError('As senhas não coincidem.'); return }
    setBusy(true)
    setError('')
    try {
      await api.acceptPasswordReset(token, password)
      onDone()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  return <RegistrationCard title="Crie uma nova senha" icon={<Mail size={21} />} onExit={onExit}>
    <form className="login-form" onSubmit={submit}>
      <label>Nova senha<input type="password" autoComplete="new-password" minLength={12} maxLength={256}
        required value={password} onChange={event => setPassword(event.target.value)} disabled={busy} /></label>
      <label>Repita a senha<input type="password" autoComplete="new-password" minLength={12} maxLength={256}
        required value={confirm} onChange={event => setConfirm(event.target.value)} disabled={busy} /></label>
      <p className="muted">Use pelo menos 12 caracteres. O link só pode ser usado uma vez.</p>
      {error && <p className="feedback" role="alert">{error}</p>}
      <button className="primary full" disabled={busy || password.length < 12 || !confirm}>
        {busy ? 'Salvando…' : 'Redefinir senha'} <ArrowRight size={16} />
      </button>
    </form>
  </RegistrationCard>
}

export function RequestRegistration({ onExit }: { onExit: () => void }) {
  const [email, setEmail] = useState('')
  const [submitted, setSubmitted] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      await api.requestRegistration(email.trim())
      setSubmitted(email.trim())
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  return <RegistrationCard title={submitted ? 'Confira sua caixa de entrada' : 'Cadastre sua empresa'}
    icon={submitted ? <Mail size={21} /> : <Building2 size={21} />} onExit={onExit}>
    {submitted ? <div className="registration-status" role="status">
      <p>Se <strong>{submitted}</strong> estiver disponível para cadastro, você receberá um link para criar sua conta.</p>
      <p>O link vale por uma hora. Você também pode conferir a pasta de spam.</p>
      <button className="secondary" type="button" onClick={() => setSubmitted('')}>Usar outro e-mail ou tentar novamente</button>
    </div> : <form className="login-form" onSubmit={submit}>
      <label>E-mail de trabalho<input type="email" autoComplete="email" maxLength={254} required value={email}
        onChange={event => setEmail(event.target.value)} disabled={busy} /></label>
      {error && <p className="feedback" role="alert">{error}</p>}
      <button className="primary full" disabled={busy || !email.trim()}>
        {busy ? 'Solicitando…' : 'Enviar link de confirmação'} <ArrowRight size={16} />
      </button>
    </form>}
  </RegistrationCard>
}

export function ConfirmRegistration({ token, onAccept, onExit }: {
  token?: string; onAccept: (user: User) => void; onExit: () => void;
}) {
  const [email, setEmail] = useState('')
  const [company, setCompany] = useState('')
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      const accepted = token
        ? await api.acceptRegistration(token, company.trim(), name.trim(), password)
        : await api.registerLocally(email.trim(), company.trim(), name.trim(), password)
      onAccept(accepted)
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  return <RegistrationCard title={token ? "Crie seu workspace" : "Crie sua conta"} icon={<Building2 size={21} />} onExit={onExit}>
    <p className="registration-intro">Você será responsável por administrar a conta da empresa e convidar as pessoas da equipe.</p>
    <form className="login-form" onSubmit={submit}>
      {!token && <label>E-mail<input type="email" autoComplete="email" maxLength={254} required
        value={email} onChange={event => setEmail(event.target.value)} disabled={busy} /></label>}
      <label>Nome da empresa<input autoComplete="organization" maxLength={100} required value={company}
        onChange={event => setCompany(event.target.value)} disabled={busy} /></label>
      <label>Seu nome<input autoComplete="name" maxLength={80} required value={name}
        onChange={event => setName(event.target.value)} disabled={busy} /></label>
      <label>Crie uma senha<input type="password" autoComplete="new-password" minLength={12} maxLength={256}
        required value={password} onChange={event => setPassword(event.target.value)} disabled={busy} /></label>
      <p className="muted">Use pelo menos 12 caracteres.</p>
      {error && <p className="feedback" role="alert">{error}</p>}
      <button className="primary full" disabled={busy || !company.trim() || !name.trim()}>
        {busy ? 'Criando…' : token ? 'Criar empresa' : 'Criar conta'} <ArrowRight size={16} />
      </button>
    </form>
  </RegistrationCard>
}
