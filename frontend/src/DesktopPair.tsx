import { CheckCircle2, MonitorSmartphone } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, errorMessage } from './api'

interface DeviceInfo {
  name: string
  platform: string
  expires_at: string
}

/**
 * Pareamento do app desktop pelo navegador: a pessoa abre esta página logada,
 * confere o computador e autoriza. O app recebe o token sozinho em seguida.
 */
export function DesktopPairView({ code, onDone }: { code: string; onDone: () => void }) {
  const [value, setValue] = useState(code)
  const [info, setInfo] = useState<DeviceInfo | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)

  useEffect(() => {
    if (!code) return undefined
    let alive = true
    api.desktopDeviceInfo(code)
      .then(result => { if (alive) setInfo(result) })
      .catch(failure => { if (alive) setError(errorMessage(failure)) })
    return () => { alive = false }
  }, [code])

  async function load(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setInfo(null)
    try {
      setInfo(await api.desktopDeviceInfo(value))
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  async function authorize() {
    setBusy(true)
    setError('')
    try {
      await api.desktopDeviceAuthorize(value)
      setDone(true)
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  return <main className="login-shell">
    <section className="login-card">
      <div className="card-heading"><MonitorSmartphone size={20} /> Parear o aplicativo ZaiZai</div>
      {done ? <>
        <p className="card-summary">
          <CheckCircle2 size={16} /> Computador autorizado! Volte para o aplicativo ZaiZai —
          ele já vai estar conectado, sem precisar colar código nenhum.
        </p>
        <button className="primary" type="button" onClick={onDone}>Ir para o ZaiZai</button>
      </> : <>
        <p className="card-summary">
          Confira se o código abaixo é o mesmo que aparece no aplicativo e autorize
          este computador a trabalhar pelos seus bots.
        </p>
        <form onSubmit={event => { void load(event) }}>
          <label>Código do aplicativo
            <input value={value} maxLength={20} disabled={busy} autoComplete="off"
              onChange={event => setValue(event.target.value)} placeholder="Ex.: K7QX-9P2W" />
          </label>
          {!info && <button className="secondary" type="submit" disabled={busy || !value.trim()}>
            {busy ? 'Conferindo…' : 'Conferir código'}
          </button>}
        </form>
        {info && <>
          <p className="card-summary">
            Computador: <strong>{info.name || 'computador'}</strong>
            {info.platform ? ` (${info.platform})` : ''} · código válido até{' '}
            {new Date(info.expires_at).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}.
          </p>
          <button className="primary" type="button" disabled={busy} onClick={() => { void authorize() }}>
            {busy ? 'Autorizando…' : 'Sim, autorizar este computador'}
          </button>
        </>}
        {error && <p className="feedback" role="alert">{error}</p>}
        <button className="text-button" type="button" onClick={onDone}>Agora não</button>
      </>}
    </section>
  </main>
}
