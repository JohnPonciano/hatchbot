import { CalendarDays, Sparkles, Leaf, Settings2, User as UserIcon, Zap } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { api, ApiError, errorMessage } from './api'
import type { CreditSettings, CreditStatus, CreditWindow, User } from './api'
import { CreditPacks } from './CreditPacks'
import { trialLeft } from './trialNotice'

const number = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 0 })
const decimal = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1 })
const date = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short' })
const REFRESH_MS = 30_000

function level(window: CreditWindow) {
  const share = window.limit > 0 ? window.used / window.limit : 1
  return share >= 1 ? 'danger' : share >= 0.8 ? 'warn' : ''
}

function Meter({ window, label }: { window: CreditWindow; label: string }) {
  const share = window.limit > 0 ? Math.min(1, window.used / window.limit) : 1
  return <div className={`meter ${level(window)}`} role="meter" aria-valuemin={0} aria-valuemax={window.limit}
    aria-valuenow={window.used} aria-label={label}><i style={{ width: `${(share * 100).toFixed(1)}%` }} /></div>
}

function Limit({ icon, label, window, note, unit = 'créditos' }: {
  icon: ReactNode; label: string; window: CreditWindow; note?: string; unit?: string;
}) {
  return <div className={`credit-limit ${level(window)}`}>
    <span className="usage-stat-label">{icon}{label}</span>
    <strong>{decimal.format(window.used)}<small> de {number.format(window.limit)} {unit}</small></strong>
    <Meter window={window} label={label} />
    {note && <small>{note}</small>}
  </div>
}

const repliesCost = (status: CreditStatus) => status.tiers.find(tier => tier.id === 'equilibrado')?.per_reply || 1

/** Quantas respostas comuns ainda cabem neste limite. */
function repliesLeft(status: CreditStatus, window: CreditWindow) {
  return Math.floor(Math.max(0, window.limit - window.used) / repliesCost(status))
}

/** Frase do topo: de onde está saindo o gasto agora. */
export function modeText(status: CreditStatus) {
  switch (status.mode) {
    case 'byok':
      return 'A IA roda com a chave própria: nada sai da franquia. O extrato registra o gasto só para consulta.'
    case 'pack':
      return `Os limites da franquia foram atingidos (${status.reason}). As respostas estão saindo dos créditos extras: restam ${number.format(status.packs_left)}.`
    case 'econ':
      return `Modo econômico: ${status.reason}. Os bots seguem respondendo no nível Rápido, e o modo agente fica pausado até o limite renovar ou um admin comprar créditos extras.`
    case 'blocked':
      if (status.own_key && !status.month.limit) return 'O seu plano usa a sua própria chave de IA. Quem administra a empresa conecta a chave em Integrações, e os bots de todos voltam a responder.'
      return `A IA parou: ${status.reason} e o modo econômico de hoje também acabou. Ela volta quando o limite renovar ou com créditos extras.`
    default:
      return 'Conta por respostas comuns. Tarefas longas e o nível Avançado gastam mais.'
  }
}

function SettingsForm({ status, onSaved }: { status: CreditStatus; onSaved: () => void }) {
  const [values, setValues] = useState<CreditSettings>(status.settings)
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState('')
  const field = (key: keyof CreditSettings, label: string, hint: string, min: number, max: number, step = 1) =>
    <label key={key}>{label}
      <input type="number" min={min} max={max} step={step} value={values[key]} required
        onChange={event => setValues({ ...values, [key]: Number(event.target.value) })} />
      <small>{hint}</small>
    </label>

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaving(true)
    try {
      await api.saveCreditSettings(values)
      setMessage('Limites salvos.')
      onSaved()
    } catch (failure) {
      setMessage(errorMessage(failure))
    } finally {
      setSaving(false)
    }
  }

  return <form className="credit-settings" onSubmit={submit}>
    {field('daily_pct', 'Limite do dia (% do mês)', 'Evita que um dia agitado gaste o mês inteiro.', 1, 100)}
    {field('weekly_pct', 'Limite da semana (% do mês)', 'Renova toda segunda-feira.', 1, 100)}
    {field('person_factor', 'Limite por pessoa (× a parte justa)', `Com ${status.users} ${status.users === 1 ? 'pessoa' : 'pessoas'}, cada uma pode usar até esse múltiplo da sua parte do dia.`, 1, 20, 0.5)}
    {field('agent_task_cap', 'Teto por tarefa do agente (créditos)', 'O agente para e avisa quando chega aqui.', 10, 5000)}
    {field('agent_tasks_daily', 'Tarefas do agente por dia', 'Vale também para quem usa a própria chave.', 0, 10000)}
    {field('auto_advanced_pct', 'Avançado automático (% do mês)', 'Quanto os bots no Automático podem gastar no nível Avançado. 0 desliga.', 0, 100)}
    {field('econ_daily_credits', 'Modo econômico por pessoa no dia', 'Respostas no nível Rápido depois que a franquia acaba. 0 desliga.', 0, 10000)}
    <div className="credit-settings-actions">
      <button className="secondary" disabled={saving}><Settings2 size={15} /> {saving ? 'Salvando…' : 'Salvar limites'}</button>
      {message && <span role="status">{message}</span>}
    </div>
  </form>
}

/** Em qual plano a empresa está e até quando vai o teste, para qualquer pessoa. */
function PlanLine({ user, plan, openPlan }: { user: User; plan: string | undefined; openPlan: () => void }) {
  if (!plan) return null
  const trial = user.plan_status === 'trial' && user.trial_ends_at
  return <p className="plan-line"><strong>Plano {plan}</strong>
    {trial && <span>Teste grátis até {date.format(new Date(trial))} · {trialLeft(trial)}</span>}
    {user.plan_status === 'past_due' && <span>Pagamento atrasado</span>}
    <button type="button" className="text-button" onClick={openPlan}>Ver planos</button>
  </p>
}

export function CreditsPanel({ user, openPlan, onExpired }: { user: User; openPlan: () => void; onExpired: () => void }) {
  const [status, setStatus] = useState<CreditStatus | null>(null)
  const [error, setError] = useState('')
  const [editing, setEditing] = useState(false)

  const load = useCallback((signal?: AbortSignal) => api.credits(signal)
    .then(result => { if (!signal?.aborted) { setStatus(result); setError('') } })
    .catch(failure => {
      if (signal?.aborted) return
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(errorMessage(failure))
    }), [onExpired])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    const timer = window.setInterval(() => void load(controller.signal), REFRESH_MS)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [load])

  if (!status) return error ? <div className="feedback" role="alert">{error}</div> : null
  // Plano sem créditos: não há saldo para mostrar.
  const byok = status.mode === 'byok' || !!status.own_key && !status.month.limit && status.packs_left === 0
  return <section className={`credits-panel mode-${status.mode}`} aria-label="Créditos de IA">
    <PlanLine user={user} plan={status.plan} openPlan={openPlan} />
    <div className="usage-credits-head">
      <div><span>{byok ? 'Créditos deste mês' : 'Ainda dá para este mês'}</span>
        {byok ? <strong>{decimal.format(status.month.used)}</strong>
          : <strong>{number.format(repliesLeft(status, status.month))}<small> respostas, mais ou menos</small></strong>}</div>
      <p>{modeText(status)}</p>
    </div>
    {!byok && <Meter window={status.month} label="Créditos usados no mês" />}

    {!byok && <p className="usage-empty">Uma resposta comum gasta cerca de {number.format(Math.max(1, repliesCost(status)))} créditos. O seu plano dá {number.format(status.month.limit)} créditos, ou cerca de {number.format(status.month.limit / repliesCost(status))} respostas por mês.</p>}
    {!byok && <p className="usage-empty">Hoje você ainda pode pedir cerca de {number.format(Math.min(repliesLeft(status, status.day), repliesLeft(status, status.person_day), repliesLeft(status, status.month)))}. Foram usados {decimal.format(status.month.used)} de {number.format(status.month.limit)} créditos no mês.</p>}

    <details className="usage-technical"><summary>Ver todos os limites</summary>
    {!byok && <div className="credit-limits">
      <Limit icon={<CalendarDays size={15} />} label="Hoje, empresa" window={status.day} />
      <Limit icon={<CalendarDays size={15} />} label="Esta semana" window={status.week} note="Renova na segunda-feira" />
      <Limit icon={<UserIcon size={15} />} label="Seu limite hoje" window={status.person_day} />
      <Limit icon={<Leaf size={15} />} label="Modo econômico hoje" window={status.econ_day} note="Só depois que a franquia acaba" />
      <Limit icon={<Zap size={15} />} label="Tarefas do agente hoje" window={status.agent_tasks} unit="tarefas"
        note={`Até ${number.format(status.agent_task_cap)} créditos por tarefa`} />
      <Limit icon={<Sparkles size={15} />} label="Avançado automático no mês" window={status.auto_advanced}
        note="Depois do teto, o Automático segue no Equilibrado" />
    </div>}

    <div className="credit-tiers">
      <h2>Quanto cada nível gasta</h2>
      <ul>{status.tiers.map(tier => <li key={tier.id}>
        <strong>{tier.label}</strong>
        <span>{byok ? 'Na sua chave' : `≈ ${decimal.format(tier.per_reply)} por resposta`}</span>
        {!byok && <small>{number.format(status.month.limit / Math.max(tier.per_reply, 0.01))} respostas com a franquia</small>}
      </li>)}</ul>
      <p className="usage-empty">No Automático, o ZaiZai escolhe o nível a cada mensagem. Você também pode fixar um nível nas configurações do bot. O modo agente usa no mínimo o Equilibrado.</p>
    </div>
    </details>

    {!byok && <CreditPacks status={status} reload={load} />}

    {status.admin && <div className="credit-admin">
      <button className="text-button" aria-expanded={editing} onClick={() => setEditing(value => !value)}>
        <Settings2 size={15} /> {editing ? 'Fechar ajustes dos limites' : 'Ajustar limites'}
      </button>
      {editing && <SettingsForm status={status} onSaved={() => void load()} />}
    </div>}
  </section>
}
