import { Building2, Check } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { errorMessage } from './api'
import { companyApi } from './companyApi'
import type { CompanyProfile, Sells } from './companyApi'

export const emptyCompany: CompanyProfile = { name: '', sells: '', segment: '', about: '', hours: '', contact: '', services: '', booking: '', delivery: '', faq: '', tone: '', manager: '' }

type TextField = Exclude<keyof CompanyProfile, 'sells' | 'name'>
interface Field { key: TextField; label: string; example: string; max: number; rows?: number }
const baseFields: Field[] = [
  { key: 'segment', label: 'Ramo', example: 'Ex.: loja de roupas femininas', max: 80 },
  { key: 'about', label: 'O que a empresa faz', example: 'Em uma ou duas frases', max: 600, rows: 2 },
  { key: 'services', label: 'Serviços ou produtos, com preço', example: 'Um por linha. Ex.: Vestido midi — R$ 189, do P ao GG', max: 3000, rows: 5 },
  { key: 'hours', label: 'Horário de atendimento', example: 'Ex.: seg. a sex., 9h às 18h; sáb., 9h às 13h', max: 300, rows: 2 },
  { key: 'contact', label: 'Endereço e contato', example: 'Rua, bairro, telefone, Instagram', max: 400, rows: 2 },
  { key: 'booking', label: 'Regras da agenda: duração, antecedência e cancelamento', example: 'Ex.: sessão de 50 min, 10 min de intervalo, online ou presencial. Marca com 24h de antecedência. Remarca ou cancela até 24h antes.', max: 800, rows: 3 },
  { key: 'delivery', label: 'Entrega, pagamento e trocas', example: 'Ex.: entrega no mesmo dia no centro, R$ 10. Pix, cartão em 3x. Troca em 7 dias.', max: 800, rows: 3 },
  { key: 'faq', label: 'Dúvidas que sempre aparecem', example: 'Ex.: Pode provar na loja? Sim. Vende no atacado? Não.', max: 3000, rows: 4 },
  { key: 'tone', label: 'Jeito de falar com o cliente', example: 'Ex.: acolhedor, sem gírias', max: 300 },
  { key: 'manager', label: 'Quem resolve o que o bot não sabe', example: 'Ex.: Rosa, dona da loja, (11) 90000-0000', max: 200 },
]

/** A mesma ficha, com as perguntas de quem vende só produto ou só serviço. */
const wording: Partial<Record<Sells, Partial<Record<TextField, Partial<Field>>>>> = {
  products: { services: { label: 'Produtos, com preço' } },
  services: {
    segment: { example: 'Ex.: instalação de ar-condicionado' },
    services: { label: 'Serviços, com preço', example: 'Um por linha. Ex.: Limpeza de split — R$ 180, leva 1 hora. Sem preço fixo? Escreva "sob orçamento".' },
    contact: { example: 'Rua, bairro, telefone, Instagram. Atende só no local do cliente? Escreva aqui.' },
    delivery: { label: 'Onde atende e pagamento', example: 'Ex.: até 20 km do centro, visita R$ 50. Pix ou cartão em 3x.' },
    faq: { example: 'Ex.: Tem garantia? 90 dias. Atende no sábado? Até as 13h.' },
    manager: { example: 'Ex.: Rosa, responsável técnica, (11) 90000-0000' },
  },
}
const sellsOptions: [Exclude<Sells, ''>, string][] = [['products', 'Produtos'], ['services', 'Serviços'], ['both', 'Os dois']]

/** Decide a equipe sugerida e o jeito de todos os bots falarem com o cliente. */
export function SellsField({ value, required, onChange }: { value: Sells; required?: boolean; onChange: (value: Sells) => void }) {
  return <fieldset className="company-sells"><legend>O que a empresa vende?</legend>
    <div className="settings-pills">{sellsOptions.map(([id, label]) => <label key={id}>
      <input type="radio" name="sells" required={required} checked={value === id} onChange={() => onChange(id)} /> {label}</label>)}</div>
  </fieldset>
}

/** Obrigatório: sem ele, o bot não sabe em nome de quem fala. */
export function CompanyName({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  return <label className="hatch-label">Nome da empresa
    <input required maxLength={100} pattern=".*\S.*" title="Escreva o nome da empresa" autoComplete="organization" placeholder="Como o cliente conhece" value={value} onChange={event => onChange(event.target.value)} /></label>
}

/** Loja não marca horário: o campo da agenda só aparece para quem presta serviço ou ainda não respondeu. */
const fieldsOf = (sells: Sells) => baseFields.filter(field => field.key !== 'booking' || sells !== 'products')
  .map(field => ({ ...field, ...wording[sells]?.[field.key] }))

/** A ficha só para ler: quem não administra confere de que empresa os bots vão falar. */
export function CompanySummary({ value }: { value: CompanyProfile }) {
  const answered = fieldsOf(value.sells).filter(field => value[field.key].trim())
  const sells = sellsOptions.find(([id]) => id === value.sells)?.[1]
  return <dl className="company-summary">{sells && <div><dt>O que a empresa vende</dt><dd>{sells === 'Os dois' ? 'Produtos e serviços' : sells}</dd></div>}{answered.map(field => <div key={field.key}><dt>{field.label}</dt><dd>{value[field.key]}</dd></div>)}</dl>
}

/** O que um cliente pergunta primeiro. Sem isso o bot não consegue rascunhar a resposta sozinho. */
const essential: TextField[] = ['services', 'hours', 'delivery']

/** O mínimo para escolher a equipe: o que vende, o ramo e, para quem marca horário, as regras da agenda. */
export const companyReady = (value: CompanyProfile) =>
  !!value.name.trim() && !!value.sells && !!value.segment.trim() && !!value.services.trim() && (value.sells === 'products' || !!value.booking.trim())

/** Campos da ficha. Usados no primeiro acesso e na página do workspace. */
export function CompanyFields({ value, required, onChange }: { value: CompanyProfile; required?: boolean; onChange: (value: CompanyProfile) => void }) {
  const fields = fieldsOf(value.sells)
  const missing = fields.filter(field => essential.includes(field.key) && !value[field.key].trim())
  const filled = fields.filter(field => value[field.key].trim()).length + (value.sells ? 1 : 0)
  const total = fields.length + 1
  return <div className="company-fields">
    <label className="company-progress"><span>{filled} de {total} campos preenchidos</span>
      <progress value={filled} max={total} /></label>
    <CompanyName value={value.name} onChange={name => onChange({ ...value, name })} />
    <SellsField value={value.sells} required={required} onChange={sells => onChange({ ...value, sells })} />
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
