import { Fragment, useState } from 'react'
import type { CompanyProfile, Place, Sells } from './companyApi'

export const emptyCompany: CompanyProfile = { name: '', sells: '', segment: '', about: '', hours: '', contact: '', services: '', visit_length: '', visit_place: '', cancel_rule: '', booking: '', delivery: '', faq: '', tone: '', manager: '' }

type TextField = Exclude<keyof CompanyProfile, 'sells' | 'name' | 'visit_place'>
interface Field { key: TextField; label: string; example: string; max: number; rows?: number; options?: string[] }
const baseFields: Field[] = [
  { key: 'segment', label: 'Ramo', example: 'Em poucas palavras, o que vocês são', max: 80 },
  { key: 'about', label: 'O que a empresa faz', example: 'Em uma ou duas frases', max: 600, rows: 2 },
  { key: 'services', label: 'Serviços ou produtos, com preço', example: 'Um por linha, com o preço depois', max: 3000, rows: 5 },
  { key: 'hours', label: 'Horário de atendimento', example: 'Ex.: seg. a sex., 9h às 18h; sáb., 9h às 13h', max: 300, rows: 2 },
  { key: 'contact', label: 'Endereço e contato', example: 'Rua, bairro, telefone, Instagram', max: 400, rows: 2 },
  { key: 'visit_length', label: 'Quanto dura cada atendimento', example: 'Ex.: 50 minutos', max: 100, options: ['30 minutos', '45 minutos', '50 minutos', '1 hora', '1 hora e 30 minutos', '2 horas', 'Depende do serviço'] },
  { key: 'cancel_rule', label: 'Até quando dá para cancelar ou remarcar', example: 'Ex.: até 24 horas antes', max: 200, options: ['Até 2 horas antes', 'Até 12 horas antes', 'Até 24 horas antes', 'Até 48 horas antes', 'A qualquer momento'] },
  { key: 'booking', label: 'Outras regras da agenda', example: 'Ex.: 10 min de intervalo entre clientes. Marca com 24h de antecedência.', max: 800, rows: 3 },
  { key: 'delivery', label: 'Entrega, pagamento e trocas', example: 'Prazo, preço e regras. Ex.: Pix ou cartão em 3x.', max: 800, rows: 3 },
  { key: 'faq', label: 'Dúvidas que sempre aparecem', example: 'Uma por linha, com a resposta', max: 3000, rows: 4 },
  { key: 'tone', label: 'Jeito de falar com o cliente', example: 'Ex.: acolhedor, sem gírias', max: 300 },
  { key: 'manager', label: 'Quem resolve o que o bot não sabe', example: 'Ex.: Rosa, responsável, (11) 90000-0000', max: 200 },
]

/** A mesma ficha, com as perguntas de quem vende só produto ou só serviço. */
const wording: Partial<Record<Sells, Partial<Record<TextField, Partial<Field>>>>> = {
  products: {
    segment: { example: 'Ex.: loja de roupas femininas' },
    services: { label: 'Produtos, com preço', example: 'Um por linha. Ex.: Vestido midi — R$ 189, do P ao GG' },
    delivery: { example: 'Ex.: entrega no mesmo dia no centro, R$ 10. Pix, cartão em 3x. Troca em 7 dias.' },
    faq: { example: 'Ex.: Pode provar na loja? Sim. Vende no atacado? Não.' },
  },
  services: {
    segment: { example: 'Ex.: instalação de ar-condicionado' },
    services: { label: 'Serviços, com preço', example: 'Um por linha. Ex.: Limpeza de split — R$ 180, leva 1 hora. Sem preço fixo? Escreva "sob orçamento".' },
    contact: { example: 'Rua, bairro, telefone, Instagram. Atende só no local do cliente? Escreva aqui.' },
    delivery: { label: 'Onde atende e pagamento', example: 'Ex.: até 20 km do centro, visita R$ 50. Pix ou cartão em 3x.' },
    faq: { example: 'Ex.: Tem garantia? 90 dias. Atende no sábado? Até as 13h.' },
    manager: { example: 'Ex.: Rosa, responsável técnica, (11) 90000-0000' },
  },
}
/** Clínica e consultório: exemplos de sessão, não de instalação. */
const care: Partial<Record<TextField, Partial<Field>>> = {
  segment: { example: 'Ex.: clínica de psicologia' },
  services: { example: 'Um por linha. Ex.: Consulta — R$ 200. Sem preço fixo? Escreva "sob avaliação".' },
  contact: { example: 'Rua, bairro, telefone, Instagram. Atende só online? Escreva aqui.' },
  delivery: { example: 'Ex.: consultório no centro e online. Pix ou cartão. Não atende convênio, mas dá recibo.' },
  faq: { example: 'Ex.: Atende convênio? Não, mas damos recibo. Atende criança? A partir de 6 anos.' },
}
const isCare = /clinic|consultor|psico|odonto|dentist|estetic|fisio|nutri|terap|medic|saude/
export const caring = (value: CompanyProfile) =>
  isCare.test(`${value.name} ${value.segment} ${value.about}`.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase())

const placeOptions: [Exclude<Place, ''>, string][] = [['onsite', 'Presencial'], ['online', 'Online'], ['both', 'Presencial e online']]
const bookingKeys: TextField[] = ['visit_length', 'cancel_rule', 'booking']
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

/** Loja não marca horário: os campos da agenda só aparecem para quem presta serviço ou ainda não respondeu. */
const fieldsOf = (value: CompanyProfile): Field[] => baseFields.filter(field => !bookingKeys.includes(field.key) || value.sells !== 'products')
  .map(field => ({ ...field, ...wording[value.sells]?.[field.key], ...(value.sells !== 'products' && caring(value) ? care[field.key] : {}) }))

/** A ficha só para ler: quem não administra confere de que empresa os bots vão falar. */
export function CompanySummary({ value }: { value: CompanyProfile }) {
  const answered = fieldsOf(value).filter(field => value[field.key].trim())
  const sells = sellsOptions.find(([id]) => id === value.sells)?.[1]
  const place = value.sells !== 'products' && placeOptions.find(([id]) => id === value.visit_place)?.[1]
  return <dl className="company-summary">{sells && <div><dt>O que a empresa vende</dt><dd>{sells === 'Os dois' ? 'Produtos e serviços' : sells}</dd></div>}{answered.map(field => <div key={field.key}><dt>{field.label}</dt><dd>{value[field.key]}</dd></div>)}{place && <div><dt>Como é o atendimento</dt><dd>{place}</dd></div>}</dl>
}

/** O que um cliente pergunta primeiro. Sem isso o bot não consegue rascunhar a resposta sozinho. */
const essential: TextField[] = ['services', 'hours', 'delivery']

/** Preenchida o bastante para escolher a equipe. Pronta, ninguém pede de novo. */
export const companyReady = (value: CompanyProfile) =>
  !!value.name.trim() && !!value.sells && [value.segment, value.about, value.services].some(text => text.trim())

function PlaceField({ value, onChange }: { value: Place; onChange: (value: Place) => void }) {
  return <fieldset className="company-sells"><legend>Como é o atendimento?</legend>
    <div className="settings-pills">{placeOptions.map(([id, label]) => <label key={id}>
      <input type="radio" name="visit-place" checked={value === id} onChange={() => onChange(id)} /> {label}</label>)}</div>
  </fieldset>
}

/** O mínimo para o primeiro bot responder: ramo, o que vende com preço e horário. O resto fica para depois. */
const firstKeys: TextField[] = ['segment', 'services', 'hours']

export function completeness(value: CompanyProfile) {
  const fields = fieldsOf(value)
  const booked = value.sells !== 'products'
  return {
    filled: fields.filter(field => value[field.key].trim()).length + (value.sells ? 1 : 0) + (booked && value.visit_place ? 1 : 0),
    total: fields.length + (booked ? 2 : 1),
  }
}

/** Campos da ficha. Na criação (`required`) só o mínimo fica à vista; depois, tudo. */
export function CompanyFields({ value, required, onChange }: { value: CompanyProfile; required?: boolean; onChange: (value: CompanyProfile) => void }) {
  const fields = fieldsOf(value)
  const { filled, total } = completeness(value)
  const missing = fields.filter(field => essential.includes(field.key) && !value[field.key].trim())
  const show = (field: Field) => <Fragment key={field.key}>
    {field.key === 'visit_length' && <PlaceField value={value.visit_place} onChange={place => onChange({ ...value, visit_place: place })} />}
    <label className="hatch-label">{field.label}
      {field.rows
        ? <textarea rows={field.rows} required={required && firstKeys.includes(field.key)} maxLength={field.max} placeholder={field.example} value={value[field.key]}
          onChange={event => onChange({ ...value, [field.key]: event.target.value })} />
        : <input list={field.options && `ficha-${field.key}`} required={required && firstKeys.includes(field.key)} maxLength={field.max} placeholder={field.example} value={value[field.key]}
          onChange={event => onChange({ ...value, [field.key]: event.target.value })} />}
      {field.options && <datalist id={`ficha-${field.key}`}>{field.options.map(option => <option key={option} value={option} />)}</datalist>}
    </label></Fragment>
  const later = fields.filter(field => !firstKeys.includes(field.key))
  // O que a IA leu do site já aparece aberto para conferir.
  const [opened] = useState(() => !required || later.some(field => field.key !== 'about' && value[field.key].trim()))
  return <div className="company-fields">
    {!required && <label className="company-progress"><span>{filled} de {total} campos preenchidos</span>
      <progress value={filled} max={total} /></label>}
    <CompanyName value={value.name} onChange={name => onChange({ ...value, name })} />
    <SellsField value={value.sells} required={required} onChange={sells => onChange({ ...value, sells })} />
    {fields.filter(field => firstKeys.includes(field.key)).map(show)}
    <details className="company-later" open={opened}>
      <summary>Mais detalhes <small>{required ? 'opcional, dá para completar depois' : 'quanto mais completo, menos o bot pergunta'}</small></summary>
      <div className="company-fields">{later.map(show)}</div>
    </details>
    {!required && missing.length > 0 && <p className="company-missing" role="status">
      Ainda falta: {missing.map(field => field.label.toLowerCase()).join('; ')}. Sem isso, os bots param e perguntam para você.
    </p>}
  </div>
}
