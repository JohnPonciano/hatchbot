import { Bell, Check, Pencil, Target, Trash2, X } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { errorMessage } from './api'
import type { Bot } from './api'
import { GoalForm, readNumber } from './GoalForm'
import { goalsApi, noticesApi } from './goalsApi'
import type { Goal, GoalInput, GoalPayload, GoalState, NoticePayload } from './goalsApi'
import { Modal } from './Spaces'
import './goals.css'

const states: Record<GoalState, { label: string; tone: string }> = {
  on_track: { label: 'No ritmo', tone: 'ok' }, reached: { label: 'Alcançada', tone: 'ok' },
  behind: { label: 'Um pouco atrás', tone: 'warn' }, late: { label: 'Atrasada', tone: 'late' },
  ended: { label: 'Prazo encerrado', tone: '' }, soon: { label: 'Ainda não começou', tone: '' },
  unmeasured: { label: 'Falta o número', tone: '' },
}
const longDay = new Intl.DateTimeFormat('pt-BR', { day: 'numeric', month: 'long' })
const clock = new Intl.DateTimeFormat('pt-BR', { hour: '2-digit', minute: '2-digit' })
const dayOf = (value: string) => longDay.format(new Date(`${value}T12:00:00`))
const percent = (value: number) => `${Math.min(100, Math.max(0, value * 100))}%`

function measured(goal: Goal) {
  if (!goal.measured_at) return goal.checked ? `${goal.bot_name} confere em ${goal.source} toda segunda, às 8h.` : 'Informe o número para acompanhar o ritmo.'
  const at = new Date(goal.measured_at)
  const when = at.toDateString() === new Date().toDateString() ? `hoje às ${clock.format(at)}` : `em ${longDay.format(at)}`
  if (goal.measured_by === 'você') return `Você informou ${when}.`
  return `${goal.measured_by} registrou ${when}${goal.source ? `. Fonte: ${goal.source}` : ''}.`
}

function deadline(goal: Goal) {
  if (goal.state === 'ended') return `terminou em ${dayOf(goal.due)}`
  if (goal.state === 'soon') return `começa em ${dayOf(goal.starts)}`
  return goal.days_left === 0 ? 'termina hoje' : goal.days_left <= 31 ? `${goal.days_left === 1 ? 'falta 1 dia' : `faltam ${goal.days_left} dias`}` : `até ${dayOf(goal.due)}`
}

/** Onde a pessoa quer chegar, o número de hoje, de onde ele veio e o que fazer nesta semana. */
export function GoalsView({ bots, ask }: { bots: Bot[]; ask: (botId: string | null, text: string) => Promise<void> }) {
  const [goals, setGoals] = useState<Goal[] | null>(null)
  const [form, setForm] = useState<'new' | Goal | null>(null)
  const [number, setNumber] = useState<Goal | null>(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const load = () => goalsApi.list().then(setGoals)
  // Abre já carregando, sem efeito.
  const [loader] = useState(() => (element: HTMLElement | null) => {
    if (element) load().catch(failure => setError(errorMessage(failure)))
  })

  async function run(key: string, work: () => Promise<unknown>) {
    setBusy(key)
    setError('')
    try {
      await work()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy('')
    }
  }
  function remove(goal: Goal) {
    if (window.confirm(`Apagar a meta “${goal.title}”? A conferência semanal dela para também.`)) void run(goal.id, async () => { await goalsApi.remove(goal.id); await load() })
  }
  const act = (goal: Goal) => run(goal.id, () => ask(goal.bot_id, goal.next_step
    ? `Vamos ao próximo passo da meta “${goal.title}”: ${goal.next_step}`
    : `Olhe a meta “${goal.title}” e me proponha um próximo passo para esta semana.`))

  return <section className="list-page goals-page" ref={loader}>
    <div className="goals-top"><div><h1>Metas</h1><p className="page-intro">Onde você quer chegar e o que a equipe faz esta semana para isso.</p></div>
      <button className="primary" onClick={() => setForm('new')}>Nova meta</button></div>
    {error && <p className="feedback" role="alert">{error}</p>}
    {goals === null ? !error && <p className="loading" role="status">Carregando metas…</p>
      : goals.length === 0 ? <div className="empty-state"><span className="empty-icon"><Target size={23} /></span><h2>Nenhuma meta ainda</h2>
        <p>Crie uma aqui ou conte no chat, como “quero faturar R$ 30 mil em janeiro”.</p></div>
      : <ul className="goal-list">{goals.map(goal => <li key={goal.id} className="goal-card" aria-label={goal.title}>
        <div className="goal-head"><h2>{goal.title}</h2><span className={`pill ${states[goal.state].tone}`}>{states[goal.state].label}</span></div>
        <p className="goal-number"><strong>{goal.current_text ?? '—'}</strong> <span>{goal.current_text ? `de ${goal.target_text}` : `alvo ${goal.target_text}`} · {deadline(goal)}</span></p>
        {goal.progress !== null && goal.expected !== null && <div className="goal-bar" role="img"
          aria-label={`${Math.round(goal.progress * 100)}% feito. O ritmo pedia ${Math.round(goal.expected * 100)}%.`}>
          <i style={{ width: percent(goal.progress) }} />{goal.state !== 'reached' && goal.expected > 0 && <em style={{ left: percent(goal.expected) }} />}</div>}
        <p className="goal-source">{measured(goal)}{goal.behind_text && goal.state !== 'ended' && ` Está ${goal.behind_text} atrás. O traço mostra onde deveria estar.`}</p>
        <div className="goal-next">
          <div><small>Próximo passo</small><p>{goal.next_step || 'Ainda não definido.'}</p></div>
          <button className="secondary small" disabled={!!busy} onClick={() => void act(goal)}>{busy === goal.id ? 'Abrindo…' : goal.next_step ? 'Fazer agora' : 'Pedir sugestão'}</button>
        </div>
        <div className="goal-actions">
          <button className="text-button small" onClick={() => setNumber(goal)}>Atualizar número</button>
          <button className="text-button small" onClick={() => setForm(goal)}><Pencil size={13} /> Editar</button>
          <button className="text-button small" disabled={!!busy} onClick={() => remove(goal)}><Trash2 size={13} /> Apagar</button>
        </div>
      </li>)}</ul>}
    {form && <GoalForm title={form === 'new' ? 'Nova meta' : 'Editar meta'} action={form === 'new' ? 'Criar meta' : 'Salvar'} bots={bots}
      goal={form === 'new' ? undefined : form} botId={form === 'new' ? null : form.bot_id} close={() => setForm(null)}
      save={async (goal, botId) => { await (form === 'new' ? goalsApi.create(goal, botId) : goalsApi.edit(form.id, goal, botId)); await load() }} />}
    {number && <NumberDialog goal={number} close={() => setNumber(null)} saved={load} />}
  </section>
}

function NumberDialog({ goal, close, saved }: { goal: Goal; close: () => void; saved: () => Promise<void> }) {
  const [error, setError] = useState('')
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const current = readNumber(String(new FormData(event.currentTarget).get('current') ?? ''))
    if (current === null) return setError('Escreva um número.')
    try {
      await goalsApi.number(goal.id, current)
      await saved()
      close()
    } catch (failure) {
      setError(errorMessage(failure))
    }
  }
  return <Modal label="Atualizar número" className="goal-dialog" onClose={close}>
    <h2>Quanto está hoje?</h2><p className="muted">{goal.title}. Alvo: {goal.target_text}.</p>
    <form onSubmit={event => void submit(event)}>
      <label>Número de hoje<input name="current" required autoFocus inputMode="decimal" placeholder={goal.current_text ?? '0'} /></label>
      {error && <p className="feedback" role="alert">{error}</p>}
      <div className="bot-delete-actions"><button type="button" className="secondary" onClick={close}>Voltar</button><button className="primary">Salvar número</button></div>
    </form>
  </Modal>
}

/** No chat: a meta que o bot propôs. Só existe depois do toque da pessoa. */
export function GoalProposalCard({ payload, messageId, bots, report, onChanged }: {
  payload: GoalPayload; messageId: number; bots: Bot[]; report: (error: unknown) => void; onChanged: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [adjusting, setAdjusting] = useState(false)
  const { goal, bot_id: botId, status } = payload
  const amount = (value: number) => `${goal.unit === 'R$' ? 'R$ ' : ''}${value.toLocaleString('pt-BR')}${goal.unit === '%' ? '%' : goal.unit && goal.unit !== 'R$' ? ` ${goal.unit}` : ''}`
  const keeper = bots.find(bot => bot.id === botId)
  async function run(work: () => Promise<unknown>) {
    setBusy(true)
    try {
      await work()
      onChanged()
    } catch (error) {
      report(error)
    } finally {
      setBusy(false)
    }
  }
  const create = async (data: GoalInput, id: string | null) => { await goalsApi.create(data, id, messageId) }
  return <div className={`card goal-proposal ${status}`}>
    <div className="card-heading"><Target size={16} /><strong>Nova meta</strong></div>
    <dl className="watch-terms">
      <div><dt>Meta</dt><dd>{goal.title}</dd></div>
      <div><dt>Alvo</dt><dd>{amount(goal.target)}</dd></div>
      <div><dt>Prazo</dt><dd>{goal.starts ? `${dayOf(goal.starts)} a ` : ''}{dayOf(goal.due)}</dd></div>
      <div><dt>Hoje</dt><dd>{goal.current === null ? 'Ainda sem número' : amount(goal.current)}</dd></div>
      <div><dt>Conferir</dt><dd>{goal.source && keeper ? `${goal.source}, toda segunda às 8h` : 'Você informa o número'}</dd></div>
      <div><dt>Quem cuida</dt><dd>{keeper?.name ?? 'Você'}</dd></div>
    </dl>
    {status === 'proposed' ? <div className="card-actions">
      <button className="primary small" disabled={busy} onClick={() => void run(() => create(goal, keeper?.id ?? null))}><Check size={15} /> {busy ? 'Criando…' : 'Criar meta'}</button>
      <button className="secondary small" disabled={busy} onClick={() => setAdjusting(true)}>Ajustar</button>
      <button className="text-button small" disabled={busy} onClick={() => void run(() => goalsApi.cancel(messageId))}>Agora não</button>
    </div> : <p className={`decision ${status === 'active' ? 'approved' : 'rejected'}`}>
      {status === 'active' ? <><Check size={14} /> Meta criada</> : <><X size={14} /> Descartada</>}</p>}
    {adjusting && <GoalForm title="Ajustar meta" action="Criar meta" goal={goal} botId={keeper?.id ?? null} bots={bots} close={() => setAdjusting(false)}
      save={async (data, id) => { await create(data, id); onChanged() }} />}
  </div>
}

const opens = { goals: 'Ver a meta', approvals: 'Abrir aprovações', replies: 'Preparar respostas' }

/** Aviso que a equipe mandou sem ser perguntada: sempre com o motivo e um jeito de dizer "agora não". */
export function NoticeCard({ text, payload, messageId, report, onChanged, go, reply }: {
  text: string; payload: NoticePayload; messageId: number; report: (error: unknown) => void; onChanged: () => void
  go: (page: 'goals' | 'approvals') => void; reply: (text: string) => void
}) {
  return <div className="card notice-card">
    <p className="notice-text">{text}</p>
    <p className="notice-why"><Bell size={13} aria-hidden="true" /> Por que avisei: {payload.why}</p>
    {payload.status === 'open' ? <div className="card-actions">
      <button className="primary small" onClick={() => payload.open === 'replies'
        ? reply('Leia as conversas não lidas no WhatsApp e prepare uma resposta para cada uma. Não envie nada sem o meu OK.') : go(payload.open)}>{opens[payload.open]}</button>
      <button className="secondary small" onClick={() => void noticesApi.dismiss(messageId).then(onChanged).catch(report)}>Agora não</button>
    </div> : <small className="muted">Certo. Não falo disso de novo por uma semana.</small>}
  </div>
}
