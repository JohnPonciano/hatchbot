import { Bot as BotIcon, Plus } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import type { BotInput, BotSuggestion as Suggestion } from './api'
import { colorOptions, focuses, shapeOptions, skillLabels } from './catalog'

// Cada sugestão ganha uma carinha própria, estável pelo nome.
function lookFor(name: string) {
  const hash = [...name].reduce((total, char) => (total * 31 + char.charCodeAt(0)) >>> 0, 7)
  return { color: colorOptions[hash % colorOptions.length], shape: shapeOptions[(hash >>> 3) % shapeOptions.length] }
}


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
      await onCreate({ name, instructions, focus: suggestion.focus, tone: 'friendly', skills: suggestion.skills ?? [], ...lookFor(name) })
    } finally {
      setBusy(false)
    }
  }

  return <div className="proposal bot-suggestion">
    <div className="proposal-heading"><BotIcon size={19} /><strong>{suggestion.name}</strong></div>
    <p className="muted">{focuses[suggestion.focus].label} · {suggestion.reason}</p>
    {!!suggestion.skills?.length && <ul className="template-tools" aria-label="Habilidades sugeridas">
      {suggestion.skills.map(skill => <li key={skill}><span className="status-pill soon">{skillLabels[skill] ?? skill}</span></li>)}
    </ul>}
    {suggestion.created_bot_id ? <button className="secondary" onClick={() => onOpen(suggestion.created_bot_id!)}>
      Abrir bot
    </button> : editing ? <form className="login-form" onSubmit={submit}>
      <label>Nome<input maxLength={48} value={name} required onChange={event => setName(event.target.value)} /></label>
      <label>Instruções<textarea rows={3} maxLength={4000} value={instructions} required
        onChange={event => setInstructions(event.target.value)} /></label>
      <div className="admin-actions">
        <button className="primary" disabled={busy || !name.trim() || !instructions.trim()}><Plus size={16} />{busy ? 'Criando…' : 'Criar bot'}</button>
        <button className="text-button" type="button" disabled={busy} onClick={() => setEditing(false)}>Voltar</button>
      </div>
    </form> : <>
      <p>{suggestion.instructions}</p>
      <button className="secondary" onClick={() => setEditing(true)}>Revisar sugestão</button>
    </>}
  </div>
}
