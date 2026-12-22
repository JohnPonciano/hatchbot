import { Building2, Check } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { errorMessage } from './api'
import { companyApi } from './companyApi'
import type { CompanyProfile } from './companyApi'

export const emptyCompany: CompanyProfile = { segment: '', about: '', hours: '', contact: '', services: '', faq: '', tone: '' }

const fields: { key: keyof CompanyProfile; label: string; example: string; max: number; rows?: number }[] = [
  { key: 'segment', label: 'Ramo', example: 'Ex.: clínica de estética', max: 80 },
  { key: 'about', label: 'O que a empresa faz', example: 'Em uma ou duas frases', max: 600, rows: 2 },
  { key: 'services', label: 'Serviços ou produtos, com preço', example: 'Um por linha. Ex.: Limpeza de pele — R$ 180', max: 3000, rows: 5 },
  { key: 'hours', label: 'Horário de atendimento', example: 'Ex.: seg. a sex., 9h às 18h; sáb., 9h às 13h', max: 300, rows: 2 },
  { key: 'contact', label: 'Endereço e contato', example: 'Rua, bairro, telefone, Instagram', max: 400, rows: 2 },
  { key: 'faq', label: 'Dúvidas que sempre aparecem', example: 'Ex.: Aceita convênio? Não. Tem estacionamento? Sim.', max: 3000, rows: 4 },
  { key: 'tone', label: 'Jeito de falar com o cliente', example: 'Ex.: acolhedor, sem gírias', max: 300 },
]

/** Campos da ficha. Usados no primeiro acesso e na página do workspace. */
export function CompanyFields({ value, onChange }: { value: CompanyProfile; onChange: (value: CompanyProfile) => void }) {
  return <div className="company-fields">
    {fields.map(field => <label key={field.key} className="hatch-label">{field.label}
      {field.rows
        ? <textarea rows={field.rows} maxLength={field.max} placeholder={field.example} value={value[field.key]}
          onChange={event => onChange({ ...value, [field.key]: event.target.value })} />
        : <input maxLength={field.max} placeholder={field.example} value={value[field.key]}
          onChange={event => onChange({ ...value, [field.key]: event.target.value })} />}
    </label>)}
  </div>
}

/** Ficha na administração: carrega ao abrir, porque quase nunca é usada nesta página. */
export function CompanyCardEditor() {
  const [card, setCard] = useState<CompanyProfile | null>(null)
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

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (card) void run(async () => { await companyApi.saveCard(card); setSaved(true) })
  }

  return <form className="bot-editor company-card" onSubmit={submit}>
    <h2><Building2 size={18} /> Ficha da empresa</h2>
    <p className="muted">Preços, horários e dúvidas que todos os bots, de todas as pessoas, usam para atender.</p>
    {error && <p className="feedback" role="alert">{error}</p>}
    {card ? <>
      <CompanyFields value={card} onChange={value => { setCard(value); setSaved(false) }} />
      {saved && <p className="integration-success" role="status"><Check size={16} /> Salvo. Os bots já usam na próxima mensagem.</p>}
      <button className="primary" disabled={busy}>{busy ? 'Salvando…' : 'Salvar ficha'}</button>
    </> : <button type="button" className="secondary" disabled={busy}
      onClick={() => void run(async () => setCard((await companyApi.card()).profile))}>{busy ? 'Abrindo…' : 'Ver e editar ficha'}</button>}
  </form>
}
