import { Building2, Check } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { errorMessage } from './api'
import { companyApi } from './companyApi'
import type { CompanyProfile } from './companyApi'

export const emptyCompany: CompanyProfile = { segment: '', about: '', hours: '', contact: '', services: '', delivery: '', faq: '', tone: '', manager: '' }

const fields: { key: keyof CompanyProfile; label: string; example: string; max: number; rows?: number }[] = [
  { key: 'segment', label: 'Ramo', example: 'Ex.: loja de roupas femininas', max: 80 },
  { key: 'about', label: 'O que a empresa faz', example: 'Em uma ou duas frases', max: 600, rows: 2 },
  { key: 'services', label: 'Serviços ou produtos, com preço', example: 'Um por linha. Ex.: Vestido midi — R$ 189, do P ao GG', max: 3000, rows: 5 },
  { key: 'hours', label: 'Horário de atendimento', example: 'Ex.: seg. a sex., 9h às 18h; sáb., 9h às 13h', max: 300, rows: 2 },
  { key: 'contact', label: 'Endereço e contato', example: 'Rua, bairro, telefone, Instagram', max: 400, rows: 2 },
  { key: 'delivery', label: 'Entrega, pagamento e trocas', example: 'Ex.: entrega no mesmo dia no centro, R$ 10. Pix, cartão em 3x. Troca em 7 dias.', max: 800, rows: 3 },
  { key: 'faq', label: 'Dúvidas que sempre aparecem', example: 'Ex.: Pode provar na loja? Sim. Vende no atacado? Não.', max: 3000, rows: 4 },
  { key: 'tone', label: 'Jeito de falar com o cliente', example: 'Ex.: acolhedor, sem gírias', max: 300 },
  { key: 'manager', label: 'Quem resolve o que o bot não sabe', example: 'Ex.: Rosa, dona da loja, (11) 90000-0000', max: 200 },
]

/** O que um cliente pergunta primeiro. Sem isso o bot não consegue rascunhar a resposta sozinho. */
const essential: (keyof CompanyProfile)[] = ['services', 'hours', 'delivery']

/** Campos da ficha. Usados no primeiro acesso e na página do workspace. */
export function CompanyFields({ value, onChange }: { value: CompanyProfile; onChange: (value: CompanyProfile) => void }) {
  const missing = fields.filter(field => essential.includes(field.key) && !value[field.key].trim())
  const filled = fields.filter(field => value[field.key].trim()).length
  return <div className="company-fields">
    <label className="company-progress"><span>{filled} de {fields.length} campos preenchidos</span>
      <progress value={filled} max={fields.length} /></label>
    {fields.map(field => <label key={field.key} className="hatch-label">{field.label}
      {field.rows
        ? <textarea rows={field.rows} maxLength={field.max} placeholder={field.example} value={value[field.key]}
          onChange={event => onChange({ ...value, [field.key]: event.target.value })} />
        : <input maxLength={field.max} placeholder={field.example} value={value[field.key]}
          onChange={event => onChange({ ...value, [field.key]: event.target.value })} />}
    </label>)}
    {missing.length > 0 && <p className="company-missing" role="status">
      Ainda falta: {missing.map(field => field.label.toLowerCase()).join('; ')}. Sem isso, os bots param e perguntam para você.
    </p>}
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
