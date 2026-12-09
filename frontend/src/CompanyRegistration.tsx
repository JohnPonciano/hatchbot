import { ArrowRight, Building2, Mail } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { api, errorMessage } from './api'
import type { User } from './api'

export type SignupMode = 'local' | 'email' | 'invite'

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
    <p className="registration-intro">Peça um convite ao administrador do seu workspace. Abra o link do convite para escolher seu nome e criar sua senha.</p>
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
      <p>Se <strong>{submitted}</strong> estiver disponível para cadastro, você receberá um link para criar seu workspace.</p>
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
    <p className="registration-intro">Você será responsável por administrar o workspace e convidar as pessoas da equipe.</p>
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
