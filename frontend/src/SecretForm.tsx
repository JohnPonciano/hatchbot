import { LockKeyhole } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent, ReactNode } from 'react'

/** Campos de senha ou chave dentro de um cartão do chat. O que é digitado não vira mensagem. */
export function SecretForm({ secret, withUser, action, working = 'Guardando…', note, problem, busy, onSubmit, children }: {
  secret: string; withUser?: boolean; action: string; working?: string; note: string; problem?: string; busy: boolean
  onSubmit: (secret: string, username: string) => void; children: ReactNode
}) {
  const [username, setUsername] = useState('')
  const [value, setValue] = useState('')

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    onSubmit(value, username.trim())
  }

  return <form className="secret-form" onSubmit={submit} autoComplete="off">
    {withUser && <input value={username} maxLength={254} required autoComplete="off" autoCapitalize="none" spellCheck={false}
      aria-label="E-mail ou usuário" placeholder="E-mail ou usuário" onChange={event => setUsername(event.target.value)} />}
    {withUser ? <input type="password" value={value} maxLength={512} required autoComplete="new-password"
      aria-label={secret} placeholder={secret} onChange={event => setValue(event.target.value)} />
      : <label>{secret}<input type="password" value={value} maxLength={4096} required autoComplete="new-password"
        onChange={event => setValue(event.target.value)} /></label>}
    {problem ? <p className="form-error" role="alert">{problem}</p> : <p className="mcp-warning"><LockKeyhole size={14} /> {note}</p>}
    <div className="card-actions">
      <button className="primary small" disabled={busy || !value || (withUser && !username.trim())}>{busy ? working : action}</button>
      {children}
    </div>
  </form>
}
