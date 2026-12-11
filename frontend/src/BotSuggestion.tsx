import { Bot as BotIcon, Plus } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import type { BotInput, BotSuggestion as Suggestion } from './api'

const focusLabels = { research: 'Consulta', analysis: 'Análise', followup: 'Acompanhamento' }

export function BotSuggestion({ suggestion, onCreate, onOpen }: {
  suggestion: Suggestion; onCreate: (input: BotInput) => Promise<void>; onOpen: (id: string) => void;
}) {
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState(suggestion.name)
  const [instructions, setInstructions] = useState(suggestion.instructions)
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    try {
      await onCreate({ name, instructions, focus: suggestion.focus, tone: 'friendly', color: 'sky', shape: 'round' })
    } finally {
      setBusy(false)
    }
  }

  return <div className="proposal bot-suggestion">
    <div className="proposal-heading"><BotIcon size={19} /><strong>{suggestion.name}</strong></div>
    <p className="muted">{focusLabels[suggestion.focus]} · {suggestion.reason}</p>
    {suggestion.created_bot_id ? <button className="secondary" onClick={() => onOpen(suggestion.created_bot_id!)}>
      Abrir Zaibot
    </button> : editing ? <form className="login-form" onSubmit={submit}>
      <label>Nome<input maxLength={48} value={name} required onChange={event => setName(event.target.value)} /></label>
      <label>Instruções<textarea rows={3} maxLength={1500} value={instructions} required
        onChange={event => setInstructions(event.target.value)} /></label>
      <div className="admin-actions">
        <button className="primary" disabled={busy || !name.trim() || !instructions.trim()}><Plus size={16} />{busy ? 'Criando…' : 'Criar Zaibot'}</button>
        <button className="text-button" type="button" disabled={busy} onClick={() => setEditing(false)}>Voltar</button>
      </div>
    </form> : <>
      <p>{suggestion.instructions}</p>
      <button className="secondary" onClick={() => setEditing(true)}>Revisar sugestão</button>
    </>}
  </div>
}
