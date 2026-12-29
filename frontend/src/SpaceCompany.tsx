import { useState } from 'react'
import { companyApi } from './companyApi'
import type { CompanyCardItem, CompanyProfile } from './companyApi'
import { CompanyFields, companyReady, emptyCompany } from './CompanyCard'
import { Modal, useSpaces } from './Spaces'
import { spacesApi } from './spacesApi'

/** Qual empresa o espaço atende. Nada vem marcado: usar a ficha de uma empresa é escolha da pessoa. */
export function SpaceCompany({ space, onDone }: { space: { id: string; name: string }; onDone: () => void }) {
  const { busy, error, run } = useSpaces()
  const [found, setFound] = useState<{ can_edit: boolean; cards: CompanyCardItem[] } | null>(null)
  const [picked, setPicked] = useState<string | undefined>()
  const [draft, setDraft] = useState<CompanyProfile | null>(null)
  const card = found?.cards.find(item => (item.id ?? '') === picked)

  const confirm = () => run(async () => {
    if (picked === 'new' && !draft) return setDraft(emptyCompany)
    await spacesApi.chooseCard(space.id, draft ? await companyApi.putCard('new', draft) : card?.id ?? null)
    onDone()
  })

  return <Modal label={`Empresa de ${space.name}`} onClose={onDone} onOpen={() => void run(async () => setFound(await companyApi.cards()))}>
    <header><h2>{draft ? 'Nova ficha' : 'Qual empresa este espaço atende?'}</h2></header>
    {error && <p className="feedback" role="alert">{error}</p>}
    {!found ? !error && <p role="status" className="muted">Carregando…</p> : <form onSubmit={event => { event.preventDefault(); void confirm() }}>
      {draft ? <CompanyFields required value={draft} onChange={setDraft} /> : <fieldset className="space-people">
        <legend>Os bots de {space.name} respondem com a ficha dela</legend>
        {found.cards.map(item => <label key={item.id ?? 'main'}>
          <input type="radio" name="card" required checked={picked === (item.id ?? '')} onChange={() => setPicked(item.id ?? '')} />
          <span><strong>{item.profile.name}</strong><small>{companyReady(item.profile) ? item.profile.segment || 'Ficha preenchida' : 'Falta preencher a ficha'}</small></span></label>)}
        {found.can_edit && <label><input type="radio" name="card" checked={picked === 'new'} onChange={() => setPicked('new')} />
          <span><strong>Outra empresa</strong><small>Preencher uma ficha nova</small></span></label>}
      </fieldset>}
      <div className="bot-delete-actions">
        <button type="button" className="secondary" disabled={busy} onClick={draft ? () => setDraft(null) : onDone}>{draft ? 'Voltar' : 'Escolher depois'}</button>
        <button className="primary" disabled={busy || picked === undefined}>{busy ? 'Salvando…' : draft ? 'Salvar ficha' : 'Continuar'}</button>
      </div>
    </form>}
  </Modal>
}
