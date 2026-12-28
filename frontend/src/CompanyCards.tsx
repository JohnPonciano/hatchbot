import { Building2, Check, Pencil, Plus } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { errorMessage } from './api'
import { companyApi } from './companyApi'
import type { CompanyCardItem, CompanyProfile } from './companyApi'
import { CompanyFields, companyReady, completeness, emptyCompany } from './CompanyCard'

const usedBy = (card: CompanyCardItem) => card.id === null
  ? ['Bots pessoais', ...card.spaces.map(space => space.name)].join(', ')
  : card.spaces.map(space => space.name).join(', ') || 'Nenhuma equipe ainda'

/** Todas as fichas na administração: a principal e as que a empresa criou para outras equipes. */
export function CompanyCards() {
  const [cards, setCards] = useState<CompanyCardItem[] | null>(null)
  const [draft, setDraft] = useState<{ id: string | null; profile: CompanyProfile } | null>(null)
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState('')

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setError('')
    try {
      await action()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  const refresh = async () => setCards((await companyApi.cards()).cards)
  // Abre já carregando, sem efeito.
  const [loader] = useState(() => (element: HTMLElement | null) => {
    if (element) refresh().catch(failure => setError(errorMessage(failure)))
  })

  function open(id: string | null, profile: CompanyProfile) {
    setDraft({ id, profile })
    setSaved(false)
    setError('')
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (draft) void run(async () => {
      await companyApi.putCard(draft.id, draft.profile)
      await refresh()
      setDraft(null)
      setSaved(true)
    })
  }

  function remove(card: CompanyCardItem) {
    if (card.id && window.confirm(`Apagar a ficha ${card.profile.name}?`)) void run(async () => {
      await companyApi.removeCard(card.id!)
      await refresh()
      setDraft(null)
    })
  }

  const editing = draft && cards?.find(card => card.id === draft.id)
  return <section className="bot-editor company-card" ref={loader} aria-label="Fichas da empresa">
    <h2><Building2 size={18} /> Fichas da empresa</h2>
    <p className="muted">Preços, horários e dúvidas que os bots usam para atender. Cada equipe usa uma ficha.</p>
    {error && <p className="feedback" role="alert">{error}</p>}
    {saved && <p className="integration-success" role="status"><Check size={16} /> Salvo. Os bots já usam na próxima mensagem.</p>}
    {!cards ? !error && <p className="muted" role="status">Carregando…</p> : draft ? <form className="company-edit" onSubmit={submit}>
      <h3>{draft.id === 'new' ? 'Nova ficha' : editing?.profile.name}</h3>
      <CompanyFields value={draft.profile} onChange={profile => setDraft({ ...draft, profile })} />
      <div className="company-actions">
        <button className="primary" disabled={busy}>{busy ? 'Salvando…' : 'Salvar ficha'}</button>
        <button type="button" className="secondary" disabled={busy} onClick={() => { setDraft(null); setError('') }}>Cancelar</button>
        {editing?.id && <button type="button" className="text-button danger-text" disabled={busy} onClick={() => remove(editing)}>Apagar ficha</button>}
      </div>
    </form> : <>
      <ul className="company-cards">{cards.map(card => <li key={card.id ?? 'main'}>
        <div><strong>{card.profile.name}{card.id === null && <small>Principal</small>}</strong>
          <span>{companyReady(card.profile) ? `${completeness(card.profile).filled} de ${completeness(card.profile).total} campos` : 'Falta preencher'} · {usedBy(card)}</span></div>
        <button type="button" className="secondary small" aria-label={`Editar ficha ${card.profile.name}`} onClick={() => open(card.id, card.profile)}><Pencil size={14} /> Editar</button>
      </li>)}</ul>
      <button type="button" className="text-button company-add" onClick={() => open('new', emptyCompany)}><Plus size={15} /> Nova ficha</button>
    </>}
  </section>
}
