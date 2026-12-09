import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { api, errorMessage } from './api'
import type { Bot, DelegationPayload } from './api'

export function DelegationDialog({ bots, botId, text, close, created }: {
  bots: Bot[]
  botId?: string
  text: string
  close: () => void
  created: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [target, setTarget] = useState(bots[0]?.id ?? '')
  const [task, setTask] = useState(text.slice(0, 1500))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => { dialog.current?.showModal() }, [])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await api.proposeDelegation(botId, target, task.trim())
      created()
    } catch (failure) {
      setError(errorMessage(failure))
      setBusy(false)
    }
  }

  return <dialog ref={dialog} className="bot-delete-dialog delegation-dialog" aria-label="Delegar tarefa"
    onCancel={event => { event.preventDefault(); if (!busy) close() }}>
    <form onSubmit={submit}>
      <h2>Delegar tarefa</h2>
      <label>Bot responsável
        <select value={target} onChange={event => setTarget(event.target.value)} required disabled={busy}>
          {bots.map(bot => <option key={bot.id} value={bot.id}>{bot.name}</option>)}
        </select>
      </label>
      <label>O que o bot deve entregar?
        <textarea value={task} onChange={event => setTask(event.target.value)} maxLength={1500}
          rows={4} required disabled={busy} />
      </label>
      {error && <p className="feedback" role="alert">{error}</p>}
      <div className="bot-delete-actions">
        <button type="button" className="secondary" onClick={close} disabled={busy}>Cancelar</button>
        <button type="submit" className="primary" disabled={busy || !target || !task.trim()}>Criar proposta</button>
      </div>
    </form>
  </dialog>
}

const statusText: Record<DelegationPayload['status'], string> = {
  review: 'Aguardando aprovação',
  queued: 'Na fila',
  running: 'Em execução',
  done: 'Concluída',
  rejected: 'Recusada',
  error: 'Não concluída',
}

export function DelegationCard({ payload, approvalId, onChanged, report }: {
  payload: DelegationPayload
  approvalId: string
  onChanged: () => void
  report: (error: unknown) => void
}) {
  const [busy, setBusy] = useState(false)

  async function decide(decision: 'approve' | 'reject') {
    setBusy(true)
    try {
      await api.decide(approvalId, decision)
      onChanged()
    } catch (error) {
      report(error)
    } finally {
      setBusy(false)
    }
  }

  return <div className="browse-card delegation-card">
    <strong>Tarefa para {payload.bot_name}</strong>
    <p>{payload.task}</p>
    <small role="status">{statusText[payload.status]}</small>
    {payload.status === 'review' && <div className="browse-actions">
      <button type="button" className="secondary" disabled={busy} onClick={() => void decide('reject')}>Recusar</button>
      <button type="button" className="primary" disabled={busy} onClick={() => void decide('approve')}>Aprovar</button>
    </div>}
  </div>
}
