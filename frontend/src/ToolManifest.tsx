import { useState } from 'react'
import { errorMessage, request } from './api'
import { labelOf } from './readable'

interface Manifest { id: string; name: string; reads: string[]; writes: string[]; approval: string; credits: number; daily: number; used: number }
const number = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 0 })

/** O que a integração lê, altera e custa, quando pede aprovação e quanto pode alterar por dia. */
export function ToolManifest({ id, admin }: { id: string; admin: boolean }) {
  const [item, setItem] = useState<Manifest | null>(null)
  const [daily, setDaily] = useState('')
  const [note, setNote] = useState('')
  const [start] = useState(() => (element: HTMLElement | null) => {
    if (element) void request<Manifest[]>('/plugins/apps/manifests').then(all => {
      const found = all.find(one => one.id === id)
      if (found) { setItem(found); setDaily(String(found.daily)) }
    }).catch(() => undefined)
  })
  async function save() {
    try {
      await request<void>(`/plugins/apps/manifests/${id}/daily`, { method: 'POST', body: { daily: Number(daily) } })
      setNote('Limite salvo.')
    } catch (failure) {
      setNote(errorMessage(failure))
    }
  }
  const list = (names: string[]) => <ul className="template-tools">{names.map(name => <li key={name} title={name}>{labelOf(name, item?.name)}</li>)}</ul>
  return <div ref={start} className="tool-manifest">{item && <>
    <p className="template-help">{item.approval} Cada uso gasta cerca de {number.format(item.credits)} créditos.</p>
    {item.reads.length > 0 && <details className="tool-actions"><summary>O que lê ({item.reads.length})</summary>{list(item.reads)}</details>}
    {item.writes.length > 0 && <details className="tool-actions"><summary>O que altera ({item.writes.length})</summary>{list(item.writes)}</details>}
    {item.writes.length > 0 && (admin
      ? <form className="tool-limit" onSubmit={event => { event.preventDefault(); void save() }}>
        <label>Alterações por dia na empresa <input type="number" min={0} max={10000} required value={daily} onChange={event => { setDaily(event.target.value); setNote('') }} /></label>
        <button className="secondary" disabled={daily === '' || daily === String(item.daily) && !note}>Salvar</button>
        <small role="status">{note || `${item.used} ${item.used === 1 ? 'usada' : 'usadas'} hoje`}</small></form>
      : <p className="template-help">Até {item.daily} alterações por dia na empresa. {item.used} {item.used === 1 ? 'usada' : 'usadas'} hoje.</p>)}
  </>}</div>
}
