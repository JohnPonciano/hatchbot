import { Archive, Gauge, Trash2 } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { errorMessage } from './api'
import type { ChatContextUsage } from './api'

export function ContextMeter({ context, disabled, clear, compact }: {
  context: ChatContextUsage; disabled: boolean; clear: () => void; compact: () => void;
}) {
  const value = Math.round(100 * Math.max(context.used / context.limit, context.chars_used / context.chars_limit))
  const description = `${context.used} de ${context.limit} mensagens recentes. `
    + `${context.chars_used.toLocaleString('pt-BR')} de ${context.chars_limit.toLocaleString('pt-BR')} caracteres. `
    + 'Compactar resume o histórico antigo e recomeça com a base; ao chegar perto de 100%, isso acontece sozinho.'
  return <div className="chat-context">
    <div className={`chat-context-meter${value >= 90 ? ' warn' : ''}`} title={description}>
      <Gauge aria-hidden="true" size={15} />
      <span>Contexto</span>
      <meter min={0} max={100} low={75} high={90}
        optimum={0} value={value} aria-label="Contexto da conversa" aria-valuetext={description} />
      <strong>{value}%</strong>
    </div>
    <button type="button" className="text-button chat-context-clear" disabled={disabled} onClick={compact}>
      <Archive aria-hidden="true" size={15} /> Compactar
    </button>
    <button type="button" className="text-button chat-context-clear" disabled={disabled} onClick={clear}>
      <Trash2 aria-hidden="true" size={15} /> Limpar chat
    </button>
  </div>
}

export function ClearContextDialog({ close, clear }: { close: () => void; clear: () => Promise<void> }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const title = useId()
  const details = useId()
  const [clearing, setClearing] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  async function confirm() {
    setClearing(true)
    setError('')
    try {
      await clear()
      close()
    } catch (failure) {
      setError(errorMessage(failure))
      setClearing(false)
    }
  }

  return <dialog ref={dialog} className="bot-delete-dialog" aria-labelledby={title} aria-describedby={details}
    onCancel={event => { event.preventDefault(); if (!clearing) close() }}>
    <h2 id={title}>Limpar contexto e chat?</h2>
    <p id={details}>A conversa será esvaziada, e a próxima resposta começará sem o contexto anterior.
      As rotinas e os vigias agendados continuam ativos.</p>
    {error && <p className="feedback" role="alert">{error}</p>}
    <div className="bot-delete-actions">
      <button type="button" className="secondary" autoFocus disabled={clearing} onClick={close}>Cancelar</button>
      <button type="button" className="primary danger-confirm" disabled={clearing}
        onClick={() => void confirm()}>{clearing ? 'Limpando…' : 'Limpar chat'}</button>
    </div>
  </dialog>
}
