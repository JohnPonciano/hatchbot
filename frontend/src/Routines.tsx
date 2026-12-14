import { Check, CircleCheck, Plus, Repeat, TriangleAlert, X } from 'lucide-react'
import { errorMessage } from './api'
import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import type { Bot, RoutineGoalInput, RoutinePayload } from './api'

/** Frequências da rotina do bot. Diária e semanal aceitam horário. */
export const goalIntervals = [
  { minutes: 60, label: 'A cada hora' },
  { minutes: 180, label: 'A cada 3 horas' },
  { minutes: 360, label: 'A cada 6 horas' },
  { minutes: 720, label: 'A cada 12 horas' },
  { minutes: 1440, label: 'Todo dia' },
  { minutes: 10080, label: 'Toda semana' },
]

export function scheduleLabel(minutes: number, at: string | null | undefined) {
  let base: string
  if (minutes % 1440 === 0) {
    const days = minutes / 1440
    base = days === 7 ? 'toda semana' : days === 1 ? 'todo dia' : `a cada ${days} dias`
  } else if (minutes % 60 === 0) {
    base = minutes === 60 ? 'a cada hora' : `a cada ${minutes / 60} horas`
  } else {
    base = `a cada ${minutes} minutos`
  }
  return at ? `${base} às ${at}` : base
}

const runProblems: Record<string, string> = {
  ask: 'Precisei da sua ação no navegador. Veja abaixo.',
  partial: 'A coleta ficou parcial. Veja o que consegui encontrar.',
  limit: 'Parei no limite desta execução. Veja abaixo onde parei.',
  stopped: 'O navegador foi parado antes de terminar.',
  error: 'Não deu certo desta vez.',
}

/** No chat: a proposta de rotina do bot (confirmar ou não) ou uma execução dela. */
export function RoutineCard({ routine, text, onConfirm, onCancel }: {
  routine: RoutinePayload; text: string;
  onConfirm: () => Promise<void>; onCancel: () => Promise<void>;
}) {
  const [busy, setBusy] = useState<'confirm' | 'cancel' | null>(null)

  async function act(kind: 'confirm' | 'cancel') {
    setBusy(kind)
    try {
      await (kind === 'confirm' ? onConfirm() : onCancel())
    } catch {
      // O erro já foi mostrado por quem chamou.
    } finally {
      setBusy(null)
    }
  }

  if (routine.stage === 'run') {
    const live = routine.status === 'queued' || routine.status === 'running'
    return <div className={`card routine-card run ${routine.status}`}>
      <div className="card-heading"><Repeat size={16} /><strong>Rotina</strong>
        <span className="card-tag">{routine.schedule}</span></div>
      <p className="card-summary">{routine.goal}</p>
      <p className={`routine-run-state ${routine.status}`}>
        {live ? <><span className="status-spinner" aria-hidden="true" /> {routine.step || 'Trabalhando…'}</>
          : routine.status === 'done' && routine.quiet ? <><CircleCheck size={14} /> Feito. Nada novo desde a última vez.</>
          : routine.status === 'done' ? <><CircleCheck size={14} /> Feito. O resultado está logo abaixo.</>
          : <><TriangleAlert size={14} /> {runProblems[routine.status] ?? runProblems.error}</>}
      </p>
      {routine.status === 'done' && routine.quiet && routine.result && <p className="routine-quiet-summary">{routine.result}</p>}
    </div>
  }

  return <div className={`card routine-card ${routine.status}`}>
    <div className="card-heading"><Repeat size={16} /><strong>Rotina</strong>
      <span className="card-tag">{routine.schedule}</span></div>
    <p className="card-summary">{text}</p>
    <dl className="watch-terms">
      <div><dt>O que eu faço</dt><dd>{routine.goal}</dd></div>
      <div><dt>Quando</dt><dd>{routine.schedule}, mesmo com o app fechado</dd></div>
    </dl>
    {routine.status === 'proposed' ? <div className="card-actions">
      <button className="primary small" disabled={!!busy} onClick={() => void act('confirm')}><Check size={15} /> {busy === 'confirm' ? 'Criando…' : 'Criar rotina'}</button>
      <button className="secondary small" disabled={!!busy} onClick={() => void act('cancel')}>{busy === 'cancel' ? 'Cancelando…' : 'Agora não'}</button>
    </div> : <p className={`decision ${routine.status === 'active' ? 'approved' : 'rejected'}`}>
      {routine.status === 'active' ? <><Check size={14} /> Rotina criada. Ela aparece em Tarefas.</> : <><X size={14} /> Cancelada</>}
    </p>}
    <small className="routine-note">Eu trabalho sozinho e te mando o resultado aqui. Nunca envio, publico ou compro nada sem o seu OK.</small>
  </div>
}

type RoutineProps = { bots: Bot[]; onCreate: (input: RoutineGoalInput) => Promise<void> }

export function RoutineDialog({ bots, goal, close, onCreate }: RoutineProps & { goal: string; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [error, setError] = useState('')
  const [done, setDone] = useState(false)
  const [pending, setPending] = useState(false)
  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  return <dialog ref={dialog} className="bot-delete-dialog" aria-labelledby="routine-title"
    onCancel={event => { if (pending) event.preventDefault(); else close() }}>
    <h2 id="routine-title">{done ? 'Rotina criada' : 'Criar rotina'}</h2>
    {done ? <>
      <p>Você pode acompanhar ou pausar a rotina em Tarefas.</p>
      <button className="secondary" onClick={close}>Fechar</button>
    </> : <>
      <p>Somente o texto do pedido será usado. Inclua os detalhes necessários para o bot trabalhar sem o histórico ou os anexos.</p>
      <RoutineForm bots={bots} initialGoal={goal} cancel={close} onCreate={async input => {
        setError('')
        setPending(true)
        try {
          await onCreate(input)
          setDone(true)
        } catch (err) {
          setError(errorMessage(err))
          throw err
        } finally {
          setPending(false)
        }
      }} />
      {error && <p role="alert">{error}</p>}
    </>}
  </dialog>
}

export function RoutineForm({ bots, onCreate, initialGoal = '', cancel }: RoutineProps & {
  initialGoal?: string; cancel?: () => void;
}) {
  const [open, setOpen] = useState(!!cancel)
  const [botId, setBotId] = useState('')
  const [goal, setGoal] = useState(initialGoal)
  const [minutes, setMinutes] = useState(1440)
  const [at, setAt] = useState('08:00')
  const [saving, setSaving] = useState(false)
  const daily = minutes % 1440 === 0
  const chosen = botId || bots[0]?.id || ''

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (saving || !chosen || !goal.trim() || goal.length > 1000) return
    setSaving(true)
    try {
      await onCreate({ bot_id: chosen, goal: goal.trim(), interval_minutes: minutes, at: daily ? at || null : null })
      setGoal('')
      setOpen(false)
    } catch {
      // O erro já foi mostrado por quem chamou.
    } finally {
      setSaving(false)
    }
  }

  if (bots.length === 0) {
    return <p className="muted section-empty">Rotinas ficam com um bot da equipe. Choque um bot no botão + para criar a primeira.</p>
  }
  if (!open) {
    return <button className="secondary small new-routine" onClick={() => setOpen(true)}><Plus size={14} /> Nova rotina</button>
  }
  return <form className="routine-form" onSubmit={event => void submit(event)}>
    <label>Bot
      <select value={chosen} onChange={event => setBotId(event.target.value)}>
        {bots.map(bot => <option key={bot.id} value={bot.id}>{bot.name}</option>)}
      </select>
    </label>
    <label className="wide">O que fazer em cada execução
      <textarea value={goal} maxLength={1000} rows={3} required
        placeholder="Ex.: Pesquisar as principais notícias de IA do dia e me mandar um resumo com os links."
        onChange={event => setGoal(event.target.value)} />
    </label>
    {goal.length > 1000 && <small className="wide" role="alert">Reduza o pedido para até 1000 caracteres. Atual: {goal.length}.</small>}
    <label>Frequência
      <select value={minutes} onChange={event => setMinutes(Number(event.target.value))}>
        {goalIntervals.map(option => <option key={option.minutes} value={option.minutes}>{option.label}</option>)}
      </select>
    </label>
    {daily && <label>Horário
      <input type="time" value={at} onChange={event => setAt(event.target.value)} />
    </label>}
    <div className="card-actions wide">
      <button className="primary small" disabled={saving || !goal.trim() || goal.length > 1000}><Check size={14} /> {saving ? 'Criando…' : 'Criar rotina'}</button>
      <button type="button" className="secondary small" disabled={saving} onClick={cancel ?? (() => setOpen(false))}>Cancelar</button>
    </div>
    <small className="routine-note wide">O bot roda sozinho, mesmo com o app fechado, e manda o resultado na conversa dele.</small>
  </form>
}
