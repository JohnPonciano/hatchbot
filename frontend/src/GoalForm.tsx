import { useState } from 'react'
import type { FormEvent } from 'react'
import { errorMessage } from './api'
import type { Bot } from './api'
import type { GoalInput } from './goalsApi'
import { Modal } from './Spaces'

/** "30.000,50" e "30000.5" viram número. Vazio ou inválido vira null. */
export function readNumber(text: string) {
  const clean = text.replace(/[^\d.,-]/g, '')
  const plain = clean.includes(',') ? clean.replace(/\./g, '').replace(',', '.')
    : /^-?\d{1,3}(\.\d{3})+$/.test(clean) ? clean.replace(/\./g, '') : clean
  return plain && Number.isFinite(Number(plain)) ? Number(plain) : null
}
const show = (value: number | null | undefined) => value === null || value === undefined ? '' : value.toLocaleString('pt-BR', { maximumFractionDigits: 2 })

/** Criar, ajustar a proposta do chat ou editar uma meta. O id "principal" é a ZaiZai, que não confere sozinha. */
export function GoalForm({ title, action, goal, botId, bots, close, save }: {
  title: string; action: string; goal?: GoalInput; botId: string | null; bots: Bot[]; close: () => void
  save: (goal: GoalInput, botId: string | null) => Promise<void>
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const editing = action === 'Salvar'

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const text = (key: string) => String(data.get(key) ?? '').trim()
    const target = readNumber(text('target'))
    if (target === null) return setError('Escreva o alvo em número.')
    setBusy(true)
    setError('')
    try {
      await save({
        title: text('title'), target, due: text('due'), starts: text('starts') || null, unit: text('unit'),
        start_value: readNumber(text('start_value')) ?? 0, current: editing ? null : readNumber(text('current')),
        source: text('source'), next_step: goal?.next_step ?? '',
      }, text('bot') || null)
      close()
    } catch (failure) {
      setError(errorMessage(failure))
      setBusy(false)
    }
  }

  return <Modal label={title} className="goal-dialog" onClose={close}>
    <h2>{title}</h2>
    <form onSubmit={event => void submit(event)}>
      <label>O que você quer alcançar
        <input name="title" required minLength={3} maxLength={120} defaultValue={goal?.title} placeholder="Faturar R$ 30.000 em janeiro" /></label>
      <div className="goal-pair">
        <label>Alvo<input name="target" required inputMode="decimal" defaultValue={show(goal?.target)} placeholder="30.000" /></label>
        <label>Medida<input name="unit" maxLength={20} list="goal-units" defaultValue={goal?.unit ?? 'R$'} placeholder="R$" /></label>
        <datalist id="goal-units"><option value="R$" /><option value="%" /><option value="clientes" /><option value="avaliações" /></datalist>
      </div>
      <div className="goal-pair">
        <label>Começa em<input name="starts" type="date" defaultValue={goal?.starts ?? new Date().toLocaleDateString('sv')} /></label>
        <label>Até<input name="due" type="date" required defaultValue={goal?.due} /></label>
      </div>
      <div className="goal-pair">
        <label>Valor no começo<input name="start_value" inputMode="decimal" defaultValue={show(goal?.start_value ?? 0)} /></label>
        {!editing && <label>Quanto está hoje<input name="current" inputMode="decimal" defaultValue={show(goal?.current)} placeholder="Se souber" /></label>}
      </div>
      <label>Quem cuida
        <select name="bot" defaultValue={botId ?? ''}><option value="">Só eu</option>
          {bots.map(bot => <option key={bot.id} value={bot.id}>{bot.name}</option>)}</select></label>
      <label>Onde conferir o número
        <input name="source" maxLength={300} defaultValue={goal?.source} placeholder="Planilha Vendas, aba Janeiro" />
        <small>Com um bot e uma fonte que ele acesse, a conferência é toda segunda às 8h e gasta créditos. Sem fonte, você informa.</small></label>
      {error && <p className="feedback" role="alert">{error}</p>}
      <div className="bot-delete-actions">
        <button type="button" className="secondary" disabled={busy} onClick={close}>Voltar</button>
        <button className="primary" disabled={busy}>{busy ? 'Salvando…' : action}</button>
      </div>
    </form>
  </Modal>
}
