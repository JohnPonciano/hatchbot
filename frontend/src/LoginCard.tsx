import { Check, Globe, KeyRound, X } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { api } from './api'
import type { BrowsePermissionPayload } from './api'
import { SecretForm } from './SecretForm'
import { siteLogins } from './siteLogins'
import './browserType.css'

/** O mesmo topo em todo cartão de login. */
export function LoginHead({ title, site }: { title: string; site: string }) {
  return <div className="site-login-head"><span><KeyRound size={18} /></span><div><strong>{title}</strong><small>{site}</small></div></div>
}

/** Login que a página pediu, em etapas no mesmo cartão: usuário e senha, depois o código, se o site mandar um. */
export function LoginCard({ payload, approvalId, onChanged, report, onOpen }: {
  payload: BrowsePermissionPayload; approvalId?: string | null; onChanged: () => void
  report: (error: unknown) => void; onOpen: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [other, setOther] = useState(false)
  const [code, setCode] = useState('')
  const { site, bot_name: bot, saved } = payload

  async function run(work: (id: string) => Promise<unknown>) {
    if (!approvalId) return
    setBusy(true)
    try {
      await work(approvalId)
      setCode('')
      onChanged()
    } catch (error) {
      report(error)
    }
    setBusy(false)
  }

  function sendCode(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run(id => siteLogins.enter(id, { code: code.trim() }))
  }

  const review = payload.status === 'review'
  const problem = !review || busy ? '' : payload.code ? payload.retry ? 'O site não aceitou esse código. Digite de novo.' : ''
    : payload.expired ? 'O código venceu. Entre de novo para o site mandar outro.'
      : payload.retry ? 'O site não aceitou. Confira e tente de novo.' : ''
  const leave = <button type="button" className="text-button" disabled={busy} onClick={() => void run(id => api.decide(id, 'reject', undefined, 'once'))}>Agora não</button>
  const byHand = <button type="button" className="text-button" disabled={busy} onClick={onOpen}><Globe size={15} /> Abrir o site</button>

  return <div className={`card approval-card site-login-card ${payload.status}`}>
    <LoginHead site={site} title={!review ? payload.status === 'approved' ? 'Login feito' : 'Login não feito' : payload.code ? 'Código de confirmação' : 'Entrar na conta'} />
    {review && !payload.code && payload.held && <p className="card-summary">O site quer mais uma confirmação, como aprovar no seu celular ou marcar uma caixinha. Confirme e toque em Já entrei.</p>}
    {!review ? <p className={`decision ${payload.status}`} role="status">{payload.status === 'approved' ? <><Check size={14} /> {bot} já pode usar {site}</> : <><X size={14} /> Cancelado</>}</p>
      : payload.code ? <form className="secret-form" onSubmit={sendCode} autoComplete="off">
        <label>Código<input value={code} maxLength={20} required inputMode="numeric" autoComplete="one-time-code" onChange={event => setCode(event.target.value)} /></label>
        {problem ? <p className="form-error" role="alert">{problem}</p> : <p className="muted site-login-hint">Digite o código que o site mandou para você.</p>}
        <div className="card-actions"><button className="primary" disabled={busy || !code.trim()}>{busy ? 'Conferindo…' : 'Confirmar código'}</button>{byHand}{leave}</div>
      </form>
        : payload.held ? <div className="card-actions">
          <button className="primary" disabled={busy} onClick={onOpen}><Globe size={15} /> Abrir o site</button>
          <button className="secondary" disabled={busy} onClick={() => void run(id => api.decide(id, 'approve', undefined, 'once'))}>Já entrei</button>{leave}</div>
          : saved && !other && !problem ? <><div className="card-actions">
            <button className="primary" disabled={busy} onClick={() => void run(id => siteLogins.enter(id, {}))}>{busy ? 'Entrando…' : `Entrar como ${saved}`}</button>
            <button type="button" className="text-button" disabled={busy} onClick={() => setOther(true)}>Usar outro login</button>{leave}</div></>
            : <SecretForm withUser secret="Senha" action="Entrar" working="Entrando…" busy={busy} problem={problem}
              note="Vai criptografado para o cofre. A IA não vê."
              onSubmit={(password, username) => void run(id => siteLogins.enter(id, { username, password }))}>{byHand}{leave}</SecretForm>}
  </div>
}
