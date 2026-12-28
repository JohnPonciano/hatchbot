import { ArrowRight, Check, Circle } from 'lucide-react'
import { useState } from 'react'
import { api, errorMessage, request } from './api'
import type { Bot, User } from './api'
import { loginUrl } from './pluginApps'
import { todayApi } from './todayApi'
import { WhatsAppPrep } from './WhatsAppPrep'

interface Step { id: 'practice' | 'whatsapp' | 'company' | 'agenda' | 'sheets'; done: boolean; services: { id: string; name: string }[] }

const texts: Record<Step['id'], { title: string; detail: string }> = {
  practice: { title: 'Aprovar a primeira resposta', detail: 'Um cliente de teste pergunta e eu respondo. Nada é enviado.' },
  whatsapp: { title: 'Conectar o WhatsApp', detail: 'Para eu ler as conversas e preparar as respostas.' },
  company: { title: 'Preços e horários', detail: 'Para eu responder com os dados certos da empresa.' },
  agenda: { title: 'Conectar sua agenda', detail: 'Para eu ver os horários livres e marcar com o seu OK.' },
  sheets: { title: 'Conectar suas planilhas', detail: 'Para eu ler e organizar os números.' },
}
// O cartão recarrega a cada mensagem nova: guarda o último estado para não piscar.
const known = new Map<string, Step[]>()

/** O bot pede na própria conversa o que falta para trabalhar. Some do caminho quando tudo está feito. */
export function FirstSteps({ bot, user, browse, openCompany, practise, onChanged }: {
  bot: Bot; user: User; browse: (target: { id: string; app?: string }) => void; openCompany: () => void; practise: (botId?: string) => Promise<void>; onChanged: () => void
}) {
  const [steps, setSteps] = useState<Step[] | null>(known.get(bot.id) ?? null)
  const [preparing, setPreparing] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const path = `/bots/${bot.id}/first-steps`

  async function load() {
    const found = await request<Step[]>(path)
    known.set(bot.id, found)
    setSteps(found)
  }
  // Abre já carregando, sem efeito.
  const [loader] = useState(() => (element: HTMLDivElement | null) => {
    if (element) load().catch(failure => setError(errorMessage(failure)))
  })

  async function connect(service: string) {
    setBusy(service)
    setError('')
    try {
      const { approval_id: approval } = await request<{ approval_id: string }>(path, { method: 'POST', body: { service } })
      const result = await api.decide(approval, 'approve')
      if (result.connect) {
        window.location.assign(await loginUrl(result.connect, approval))
        return
      }
      await load()
    } catch (failure) {
      setError(errorMessage(failure))
    }
    setBusy('')
    onChanged()
  }

  function actions(step: Step) {
    if (step.id === 'practice') return <button type="button" className="primary small" disabled={!!busy} onClick={() => {
      setBusy('practice')
      setError('')
      practise(bot.id).catch(failure => setError(errorMessage(failure))).finally(() => setBusy(''))
    }}>{busy === 'practice' ? 'Preparando…' : 'Ver resposta'}</button>
    if (step.id === 'whatsapp') return <button type="button" className="secondary small" onClick={() => setPreparing(true)}>Conectar</button>
    if (step.id === 'company') return user.role === 'admin'
      ? <button type="button" className="secondary small" onClick={openCompany}>Preencher <ArrowRight size={14} /></button>
      : <small>Peça a quem administra a empresa.</small>
    return step.services.map(service => <button key={service.id} type="button" className="secondary small" disabled={!!busy}
      onClick={() => void connect(service.id)}>{busy === service.id ? 'Abrindo…' : service.name}</button>)
  }

  const ready = !!steps?.length && steps.every(step => step.done)
  return <div className="card first-steps" ref={loader}>
    {steps?.map(step => <div key={step.id} className={step.done ? 'done' : ''}>
      {step.done ? <Check size={17} aria-label="Feito" /> : <Circle size={17} aria-hidden="true" />}
      <p><strong>{texts[step.id].title}</strong>{!step.done && <span>{texts[step.id].detail}</span>}</p>
      {!step.done && <div className="card-actions">{actions(step)}</div>}
    </div>)}
    {!steps && !error && <p className="muted" role="status">Carregando…</p>}
    {steps && <p className="card-summary">{ready ? 'Tudo pronto. Pode me pedir o que precisar.' : 'Pode deixar para depois e já ir conversando comigo.'}</p>}
    {error && <p className="feedback" role="alert">{error}</p>}
    {preparing && <WhatsAppPrep name={bot.name} onClose={() => setPreparing(false)} onOpen={() => {
      setPreparing(false)
      browse({ id: bot.id, app: 'whatsapp' })
      void todayApi.follow(bot.id).catch(() => undefined)
    }} />}
  </div>
}
