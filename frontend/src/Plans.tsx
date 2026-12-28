import { Check } from 'lucide-react'
import { useState } from 'react'
import { errorMessage } from './api'
import type { User } from './api'
import { billingApi, orderStates } from './billingApi'
import type { PlanForSale, PlansView } from './billingApi'
import { Payment } from './Payment'
import { Modal } from './Spaces'
import { trialDays, trialLeft } from './trialNotice'
import './plans.css'

const number = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 0 })
const money = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' })
const day = new Intl.DateTimeFormat('pt-BR', { day: '2-digit', month: 'long' })
const people = (count: number | null) => count ? `${count === 1 ? '1 pessoa' : `Até ${number.format(count)} pessoas`}` : 'Pessoas sem limite'

/** Estimativa para baixo e redonda, como na página de vendas. */
const about = (replies: number) => number.format(Math.floor(replies / (replies < 1000 ? 10 : 100)) * (replies < 1000 ? 10 : 100))

function PlanCard({ plan, view, trial, active, admin, choose }: {
  plan: PlanForSale; view: PlansView; trial: boolean; active: boolean; admin: boolean; choose: () => void
}) {
  // No teste a empresa ainda não assinou nenhum.
  const current = !trial && view.current.plan === plan.id
  const now = view.plans.find(item => item.id === view.current.plan)
  const asked = view.order?.plan === plan.id && view.order.state === 'pending'
  // Plano atrasado ou cancelado: dá para pagar o mesmo de novo.
  const action = current ? 'Renovar' : trial || !now ? 'Assinar' : plan.price_cents > now.price_cents ? 'Subir para' : 'Mudar para'
  return <li className={`plan-card ${current ? 'current' : ''}`}>
    <h2>{plan.label}{current && <span className="plan-tag">Seu plano</span>}</h2>
    <p className="plan-price"><strong>{money.format(plan.price_cents / 100)}</strong> por mês</p>
    <ul>
      <li><Check size={15} /> {number.format(plan.monthly_credits)} créditos por mês, cerca de {about(plan.replies)} respostas</li>
      <li><Check size={15} /> {people(plan.users)}</li>
      <li><Check size={15} /> Até {number.format(plan.bots)} bots</li>
      <li><Check size={15} /> {plan.machines === 1 ? '1 bot navegando por vez' : `${plan.machines} bots navegando ao mesmo tempo`}</li>
    </ul>
    {admin && !(current && active) && <button className={asked ? 'secondary' : 'primary'} disabled={asked} onClick={choose}>
      {asked ? 'Pedido feito' : `${action} ${plan.label}`}</button>}
  </li>
}

/** Os planos à venda, o de hoje e o pedido aberto. Também aparece quando o teste acaba. */
export function PlansPanel({ user }: { user: User }) {
  const [view, setView] = useState<PlansView | null>(null)
  const [chosen, setChosen] = useState<PlanForSale | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const run = async (action: () => Promise<PlansView>) => {
    setBusy(true)
    setError('')
    try {
      setView(await action())
      setChosen(null)
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }
  // Abre já carregando, sem efeito.
  const [loader] = useState(() => (element: HTMLDivElement | null) => { if (element) void run(billingApi.plans) })

  const trial = user.plan_status === 'trial'
  const admin = user.role === 'admin'
  const order = view?.order
  const link = order ? order.link : user.plan_status === 'active' ? '' : user.payment_link
  return <div className="plans-panel" ref={loader}>
    {error && !chosen && <p className="feedback" role="alert">{error}</p>}
    {!view ? !error && <p className="loading" role="status">Carregando planos…</p> : <>
      {trial && user.trial_ends_at && <p className="plan-now"><strong>{trialDays(user.trial_ends_at) > 0 ? `Teste grátis: ${trialLeft(user.trial_ends_at)}` : 'Seu teste grátis acabou'}</strong>
        <span>{trialDays(user.trial_ends_at) > 0 ? `Vai até ${day.format(new Date(user.trial_ends_at))}, sem cartão. Escolha um plano para continuar depois.` : 'Escolha um plano para os bots voltarem.'}</span></p>}
      {!trial && !view.current.for_sale && <p className="plan-now"><strong>Seu plano hoje: {view.current.label}</strong>
        <span>Combinado direto com a ZaiZai: {number.format(view.current.monthly_credits)} créditos por mês, {people(view.current.users).toLowerCase()} e até {number.format(view.current.bots)} bots. Ele continua valendo até você trocar.</span></p>}
      {admin && (order || link) && <section className="plan-order" aria-label="Pagamento do plano">
        {order && <h2>Plano {order.label} · {money.format(order.price_cents / 100)} por mês <span className={`order-state ${order.state}`}>{orderStates[order.state]}</span></h2>}
        {order?.state === 'expired' ? <p>Este pedido passou de 7 dias sem pagamento. Escolha o plano de novo para continuar.</p>
          : link ? <><Payment link={link} />
            <p className="muted">O plano muda quando o pagamento for confirmado. Seus bots e conversas continuam iguais.</p></>
            : <p>Recebemos o seu pedido. O link de pagamento aparece aqui assim que for criado, e nada muda até você pagar.</p>}
        {order && <button className="text-button" disabled={busy} onClick={() => void run(billingApi.cancelPlan)}>Cancelar pedido</button>}
      </section>}
      <ul className="plan-cards">{view.plans.map(plan => <PlanCard key={plan.id} plan={plan} view={view} trial={trial} active={user.plan_status === 'active'} admin={admin}
        choose={() => { setError(''); setChosen(plan) }} />)}</ul>
      <p className="muted">Uma resposta comum gasta cerca de {number.format(Math.max(1, view.per_reply))} créditos. Tarefas longas no navegador gastam mais. Se precisar, dá para comprar créditos extras em Uso e limites.</p>
      <p className="muted">Mais de 10 pessoas ou mais bots? <a href="https://xunseen.com/#precos" target="_blank" rel="noreferrer">Veja os adicionais e o Enterprise</a>.</p>
      {!admin && <p className="muted">Quem administra a empresa pode trocar o plano.</p>}
    </>}
    {chosen && <Modal label={`Confirmar plano ${chosen.label}`} onClose={() => { if (!busy) setChosen(null) }}>
      <header><h2>Confirmar plano {chosen.label}</h2></header>
      {error && <p className="feedback" role="alert">{error}</p>}
      <dl className="order-summary">
        <div><dt>Valor</dt><dd>{money.format(chosen.price_cents / 100)} por mês</dd></div>
        <div><dt>Inclui</dt><dd>{people(chosen.users)}, até {number.format(chosen.bots)} bots e {number.format(chosen.monthly_credits)} créditos por mês</dd></div>
        <div><dt>Pagamento</dt><dd>Pelo link que aparece depois de confirmar</dd></div>
      </dl>
      <p className="muted">Nada é cobrado agora. O plano muda só quando o pagamento for confirmado, e você pode cancelar o pedido antes disso.</p>
      <div className="bot-delete-actions">
        <button className="secondary" disabled={busy} onClick={() => setChosen(null)}>Voltar</button>
        <button className="primary" autoFocus disabled={busy} onClick={() => void run(() => billingApi.orderPlan(chosen.id))}>{busy ? 'Enviando…' : 'Confirmar pedido'}</button>
      </div>
    </Modal>}
  </div>
}

export function PlansPage({ user }: { user: User }) {
  return <section className="list-page plans-page">
    <h1>Planos</h1>
    <p className="page-intro">Todos com IA inclusa. Troque quando quiser.</p>
    <PlansPanel user={user} />
  </section>
}
