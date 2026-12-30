import { useState } from 'react'
import { api, request } from './api'
import type { PlatformCompanyDetail } from './api'
import type { CustomTerms } from './billingApi'
import { money, number } from './PlatformShared'
import type { Run } from './PlatformShared'

const fixed = { personal: 'Personal', starter: 'Starter', equipe: 'Equipe', essencial: 'Essencial (antigo)', profissional: 'Profissional (antigo)', escala: 'Escala (antigo)' }

/** Troca o plano da empresa: um dos fixos com extras, ou um sob medida só para ela. */
export function CompanyPlan({ company, run }: { company: PlatformCompanyDetail; run: Run }) {
  const offer = company.plan_offer
  const [plan, setPlan] = useState(offer ? 'custom' : company.plan)
  const [extras, setExtras] = useState({ extra_bots: company.extra_bots, extra_seats: company.extra_seats, extra_machines: company.extra_machines })
  const extra = (key: keyof typeof extras, label: string, max: number) => <label>{label}<input type="number" min={0} max={max}
    value={extras[key]} onChange={event => setExtras({ ...extras, [key]: Number(event.target.value) })} /></label>
  return <>
    {offer && <div className="platform-offer">
      <div><strong>Proposta enviada: {offer.label}</strong>
        <small>{money.format(offer.price_cents / 100)} por mês. Aparece em Planos para quem administra {company.name}, e nada muda até o pagamento.</small></div>
      <button className="text-button" onClick={() => {
        if (window.confirm(`Retirar a proposta ${offer.label}? O pedido dela, se houver, é cancelado. O plano de hoje não muda.`)) {
          void run(() => request(`/platform/companies/${company.id}/custom-plan`, { method: 'DELETE' }), 'Proposta retirada.')
        }
      }}>Retirar proposta</button>
    </div>}
    <label className="platform-plan-pick">Plano<select value={plan} onChange={event => setPlan(event.target.value)}>
      <option value="custom">Sob medida para esta empresa</option>
      {Object.entries(fixed).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
    </select></label>
    {plan === 'custom' ? <CustomForm company={company} run={run} /> : <form className="platform-inline-form" onSubmit={event => {
      event.preventDefault()
      void run(() => api.platformCompany(company.id, { plan, ...extras }), `Plano de ${company.name} atualizado.`)
    }}>
      {extra('extra_bots', 'Bots extras', 100000)}{extra('extra_seats', 'Assentos extras', 100000)}{extra('extra_machines', 'Máquinas extras', 1000)}
      <button className="secondary small">Salvar plano e extras</button>
      <small className="muted">Trocar de plano redefine a franquia mensal para a do plano; créditos extras de pacotes continuam valendo.</small>
    </form>}
  </>
}

function CustomForm({ company, run }: { company: PlatformCompanyDetail; run: Run }) {
  // Começa da proposta aberta, do sob medida atual ou do que a empresa já tem hoje.
  const start = company.plan_offer ?? company.custom_plan
  const now = company.plan_limits
  const [label, setLabel] = useState(start?.label ?? `Plano ${company.name}`.slice(0, 60))
  const [price, setPrice] = useState(start ? (start.price_cents / 100).toFixed(2) : '')
  const [credits, setCredits] = useState(String(start?.monthly_credits ?? company.monthly_credits))
  const [bots, setBots] = useState(String(start?.bots ?? now.bots))
  const [users, setUsers] = useState(String((start ? start.users : now.users) ?? ''))
  const [machines, setMachines] = useState(String(start?.machines ?? now.machines))
  const [ownKey, setOwnKey] = useState(start?.own_key ?? company.own_key)
  const [notes, setNotes] = useState(start?.notes ?? '')
  const terms: CustomTerms = {
    label: label.trim(), price_cents: Math.round(Number(price) * 100), monthly_credits: ownKey ? 0 : Number(credits),
    bots: Number(bots), users: users ? Number(users) : null, machines: Number(machines), own_key: ownKey, notes: notes.trim(),
  }
  const save = (mode: 'offer' | 'apply', done: string) =>
    run(() => request(`/platform/companies/${company.id}/custom-plan`, { method: 'PUT', body: { mode, terms } }), done)
  const amount = (name: string, value: string, set: (value: string) => void, max: number, min = 1) => <label>{name}
    <input type="number" inputMode="numeric" required min={min} max={max} value={value} onChange={event => set(event.target.value)} /></label>

  return <form className="platform-custom" onSubmit={event => {
    event.preventDefault()
    const apply = (event.nativeEvent as SubmitEvent).submitter?.getAttribute('value') === 'apply'
    if (!apply) return void save('offer', `Proposta enviada para ${company.name}.`)
    const used = company.plan_usage
    const over = used.bots > terms.bots || (terms.users !== null && used.users > terms.users)
    if (window.confirm(`Aplicar ${terms.label} em ${company.name} agora, sem esperar pagamento?`
      + (over ? ` Ela já usa ${number.format(used.bots)} bots e ${number.format(used.users)} pessoas, acima do novo limite: nada é apagado, mas não dá para criar mais.` : ''))) {
      void save('apply', `${terms.label} já vale para ${company.name}.`)
    }
  }}>
    <label className="wide">Nome do plano<input required maxLength={60} value={label} onChange={event => setLabel(event.target.value)} /></label>
    <label>Preço por mês (R$)<input type="number" inputMode="decimal" required min={0} max={1000000} step="0.01" placeholder="799,00" value={price} onChange={event => setPrice(event.target.value)} /></label>
    {!ownKey && amount('Créditos por mês', credits, setCredits, 10000000, 0)}
    {amount('Bots', bots, setBots, 100000)}
    <label>Pessoas<input type="number" inputMode="numeric" min={1} max={100000} placeholder="Sem limite" value={users} onChange={event => setUsers(event.target.value)} /></label>
    {amount('Computadores', machines, setMachines, 1000)}
    <label className="wide platform-check"><input type="checkbox" checked={ownKey} onChange={event => setOwnKey(event.target.checked)} /> A empresa usa a própria chave de IA (sem créditos)</label>
    <label className="wide">O que mais está incluso <textarea rows={2} maxLength={500} value={notes} placeholder="Ex.: implantação, treinamento da equipe, atendimento em até 4 h"
      onChange={event => setNotes(event.target.value)} /></label>
    <div className="platform-custom-actions wide">
      <button className="primary small" value="offer" disabled={!terms.price_cents}>Enviar proposta</button>
      <button className="secondary small" value="apply">Aplicar agora</button>
    </div>
    <small className="muted wide">Os números são o total, já com os extras. O link de pagamento da proposta é o de Teste e pagamento, logo abaixo.</small>
  </form>
}
