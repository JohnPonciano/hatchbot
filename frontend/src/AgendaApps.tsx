import { Check } from 'lucide-react'
import { useState } from 'react'
import { errorMessage } from './api'
import { loadTools, openLogin } from './pluginApps'
import type { Tool } from './pluginApps'
import { Logo } from './Plugins'

const agendas = ['google-agenda', 'calendly', 'calcom']

/** No primeiro acesso: as agendas de Integrações. O login volta para lá, para escolher os bots. */
export function AgendaApps({ beforeLeaving }: { beforeLeaving?: () => Promise<void> }) {
  const [tools, setTools] = useState<Tool[]>([])
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  // Abre já carregando, sem efeito. Se falhar, o passo segue sem este bloco.
  const [loader] = useState(() => (element: HTMLDivElement | null) => {
    if (element) loadTools().then(found => setTools(found.tools.filter(tool => agendas.includes(tool.id) && tool.ready))).catch(() => undefined)
  })

  async function enter(tool: Tool) {
    setBusy(tool.id)
    setError('')
    try {
      await beforeLeaving?.()
      await openLogin(tool)
    } catch (failure) {
      setError(errorMessage(failure))
      setBusy('')
    }
  }

  return <div className="agenda-apps" ref={loader}>
    {tools.length > 0 && <>
      <h2>Você usa alguma agenda?</h2>
      <p>Conecte para os bots verem seus horários e marcarem com o seu OK.</p>
      <div className="hatch-apps">{tools.map(tool => <button key={tool.id} type="button" className={`hatch-app ${tool.connected ? 'connected' : ''}`}
        disabled={!!busy || tool.connected} onClick={() => void enter(tool)}>
        <Logo tool={tool} /><strong>{tool.name}</strong>
        <small>{tool.connected ? <><Check size={13} /> Conectado</> : busy === tool.id ? 'Abrindo…' : 'Entrar'}</small>
      </button>)}</div>
    </>}
    {error && <p className="feedback" role="alert">{error}</p>}
  </div>
}
