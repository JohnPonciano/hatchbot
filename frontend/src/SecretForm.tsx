import { LockKeyhole } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent, ReactNode } from 'react'

/** Campos de senha ou chave dentro de um cartão do chat. O que é digitado não vira mensagem. */
export function SecretForm({ secret, withUser, action, note, busy, onSubmit, children }: {
  secret: string; withUser?: boolean; action: string; note: string; busy: boolean
  onSubmit: (secret: string, username: string) => void; children: ReactNode
}) {
  const [username, setUsername] = useState('')
  const [value, setValue] = useState('')

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    onSubmit(value, username.trim())
  }

  return <form className="secret-form" onSubmit={submit} autoComplete="off">
    {withUser && <label>E-mail ou usuário<input value={username} maxLength={254} required autoComplete="off" autoCapitalize="none"
      spellCheck={false} onChange={event => setUsername(event.target.value)} /></label>}
    <label>{secret}<input type="password" value={value} maxLength={withUser ? 512 : 4096} required autoComplete="new-password"
      onChange={event => setValue(event.target.value)} /></label>
    <p className="mcp-warning"><LockKeyhole size={14} /> {note}</p>
    <div className="card-actions">
      <button className="primary small" disabled={busy || !value || (withUser && !username.trim())}>{busy ? 'Guardando…' : action}</button>
      {children}
    </div>
  </form>
}
