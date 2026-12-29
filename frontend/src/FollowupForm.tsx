import { Check, UsersRound, X } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { errorMessage } from './api'
import type { Bot } from './api'
import { customersApi } from './customersApi'
import type { FollowupInput, FollowupKind, FollowupPayload } from './customersApi'
import { Modal } from './Spaces'
import './goals.css'
import './customers.css'

export const kinds: Record<FollowupKind, { label: string; every: number; most: number }> = {
  payment: { label: 'Lembrar pagamento', every: 3, most: 3 },
  back: { label: 'Chamar de volta', every: 7, most: 2 },
  review: { label: 'Pedir avaliação', every: 7, most: 2 },
}
const order = ['Primeira mensagem', 'Se não responder', 'Última tentativa']
const day = (value: string) => new Date(`${value}T12:00:00`).toLocaleDateString('pt-BR', { day: 'numeric', month: 'long' })

export function FollowupForm({ title, input, botId, bots, close, save }: {
  title: string; input?: FollowupInput; botId: string | null; bots: Bot[]; close: () => void
  save: (input: FollowupInput, botId: string) => Promise<void>
}) {
  const [kind, setKind] = useState<FollowupKind>(input?.kind ?? 'payment')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const rule = kinds[kind]

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const text = (key: string) => String(data.get(key) ?? '').trim()
    setBusy(true)
    setError('')
    try {
      await save({ customer: text('customer'), kind, starts: text('starts') || null,
        texts: order.slice(0, rule.most).map((_, index) => text(`text${index}`)).filter(Boolean) }, text('bot'))
      close()
    } catch (failure) {
      setError(errorMessage(failure))
      setBusy(false)
    }
  }

  return <Modal label={title} className="goal-dialog" onClose={close}>
    <h2>{title}</h2>
    <form onSubmit={event => void submit(event)}>
      <label>Cliente<input name="customer" required minLength={2} maxLength={120} defaultValue={input?.customer} placeholder="Nome como aparece no WhatsApp" /></label>
      <div className="goal-pair">
        <label>Para quê<select value={kind} onChange={event => setKind(event.target.value as FollowupKind)}>
          {Object.entries(kinds).map(([id, item]) => <option key={id} value={id}>{item.label}</option>)}</select></label>
        <label>Quem acompanha<select name="bot" required defaultValue={botId ?? bots[0]?.id}>
          {bots.map(bot => <option key={bot.id} value={bot.id}>{bot.name}</option>)}</select></label>
      </div>
      {order.slice(0, rule.most).map((label, index) => <label key={label}>{label}{index > 0 && <small>{rule.every} dias depois. Vazio = não insistir.</small>}
        <textarea name={`text${index}`} rows={3} required={index === 0} minLength={10} maxLength={600} defaultValue={input?.texts[index]} /></label>)}
      <label>Começar em<input name="starts" type="date" defaultValue={input?.starts ?? ''} /><small>Vazio = no próximo horário livre, de segunda a sábado, das 9h às 18h.</small></label>
      {error && <p className="feedback" role="alert">{error}</p>}
      <div className="bot-delete-actions">
        <button type="button" className="secondary" disabled={busy} onClick={close}>Voltar</button>
        <button className="primary" disabled={busy}>{busy ? 'Salvando…' : 'Começar'}</button>
      </div>
    </form>
  </Modal>
}

/** No chat: o acompanhamento que o bot propôs. Só começa depois do toque da pessoa. */
export function FollowupCard({ payload, messageId, bots, report, onChanged }: {
  payload: FollowupPayload; messageId: number; bots: Bot[]; report: (error: unknown) => void; onChanged: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [adjusting, setAdjusting] = useState(false)
  const { status, customer, kind, texts, starts } = payload
  const keeper = bots.find(bot => bot.id === payload.bot_id)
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
  return <div className={`card goal-proposal ${status}`}>
    <div className="card-heading"><UsersRound size={16} /><strong>{kinds[kind].label}</strong></div>
    <dl className="watch-terms">
      <div><dt>Cliente</dt><dd>{customer}</dd></div>
      <div><dt>Começa</dt><dd>{starts ? day(starts) : 'No próximo horário livre'}</dd></div>
      {texts.map((text, index) => <div key={index}><dt>{index === 0 ? 'Mensagem' : `${kinds[kind].every * index} dias depois`}</dt><dd className="followup-text">{text}</dd></div>)}
      <div><dt>Para se</dt><dd>{kind === 'payment' ? 'responder, pagar ou pedir para parar' : 'responder ou pedir para parar'}</dd></div>
    </dl>
    {status === 'proposed' ? <div className="card-actions">
      <button className="primary small" disabled={busy || !keeper} onClick={() => keeper && void run(() => customersApi.follow(payload, keeper.id, messageId))}><Check size={15} /> {busy ? 'Começando…' : 'Começar'}</button>
      <button className="secondary small" disabled={busy} onClick={() => setAdjusting(true)}>Ajustar</button>
      <button className="text-button small" disabled={busy} onClick={() => void run(() => customersApi.cancel(messageId))}>Agora não</button>
    </div> : <p className={`decision ${status === 'active' ? 'approved' : 'rejected'}`}>
      {status === 'active' ? <><Check size={14} /> Acompanhando. Veja em Clientes</> : <><X size={14} /> Descartado</>}</p>}
    {adjusting && <FollowupForm title="Ajustar acompanhamento" input={payload} botId={keeper?.id ?? null} bots={bots} close={() => setAdjusting(false)}
      save={async (input, id) => { await customersApi.follow(input, id, messageId); onChanged() }} />}
  </div>
}
