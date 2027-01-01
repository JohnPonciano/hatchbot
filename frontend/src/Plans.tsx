import { Check } from 'lucide-react'
import { useState } from 'react'
import { errorMessage } from './api'
import type { User } from './api'
import { billingApi, orderStates } from './billingApi'
import type { PlanForSale, PlansView } from './billingApi'
import { OrderWatch, Payment, PixPayment } from './Payment'
import { Modal } from './Spaces'
import { trialDays, trialLeft } from './trialNotice'
import './plans.css'

const number = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 0 })
const money = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' })
const day = new Intl.DateTimeFormat('pt-BR', { day: '2-digit', month: 'long' })
const people = (count: number | null) => count ? `${count === 1 ? '1 pessoa' : `Até ${number.format(count)} pessoas`}` : 'Pessoas sem limite'

/** Estimativa para baixo e redonda, como na página de vendas. */
const about = (replies: number) => number.format(Math.floor(replies / (replies < 1000 ? 10 : 100)) * (replies < 1000 ? 10 : 100))

/** As duas versões de xunseen.com: com créditos inclusos ou com a chave da empresa. */
const versions = [{ ownKey: false, label: 'Com IA inclusa' }, { ownKey: true, label: 'Com minha chave de IA' }]
const planPrice = (plan: PlanForSale, ownKey: boolean) => ownKey ? plan.own_key_cents : plan.price_cents
const audience: Record<PlanForSale['id'], string> = {
  personal: 'Para quem trabalha sozinho', starter: 'Para duplas e pequenos negócios', equipe: 'Para empresas com 3 a 10 pessoas',
}
const talk = (contact: string, text: string) => `${contact}?text=${encodeURIComponent(text)}`

function PlanCard({ plan, view, ownKey, trial, active, admin, choose }: {
  plan: PlanForSale; view: PlansView; ownKey: boolean; trial: boolean; active: boolean; admin: boolean; choose: () => void
}) {
  // No teste a empresa ainda não assinou nenhum.
  const current = !trial && view.current.plan === plan.id && view.current.own_key === ownKey
  const now = view.plans.find(item => item.id === view.current.plan)
  const asked = view.order?.plan === plan.id && view.order.own_key === ownKey && view.order.state === 'pending'
  const price = planPrice(plan, ownKey)
  // Plano atrasado ou cancelado: dá para pagar o mesmo de novo.
  const action = current ? 'Renovar' : trial || !now ? 'Assinar' : price > planPrice(now, view.current.own_key) ? 'Subir para' : 'Mudar para'
  return <li className={`plan-card ${current ? 'current' : ''}`}>
    <h2>{plan.label}{current && <span className="plan-tag">Seu plano</span>}</h2>
    <p className="muted">{audience[plan.id]}</p>
    <p className="plan-price"><strong>{money.format(price / 100)}</strong> por mês</p>
    <ul>
      <li><Check size={15} /> {ownKey ? 'Sem créditos inclusos: a IA fica por sua conta'
        : `${number.format(plan.monthly_credits)} créditos por mês, cerca de ${about(plan.replies)} respostas`}</li>
      <li><Check size={15} /> {people(plan.users)}</li>
      <li><Check size={15} /> Até {number.format(plan.bots)} bots</li>
      <li><Check size={15} /> {plan.machines === 1 ? '1 computador, com 1 bot navegando por vez' : `${plan.machines} bots navegando ao mesmo tempo`}</li>
      {plan.users !== 1 && <li><Check size={15} /> Espaços de trabalho para dividir bots com a equipe</li>}
      <li><Check size={15} /> Chat, memória e tarefas agendadas</li>
    </ul>
    {admin && !(current && active) && <button className={asked ? 'secondary' : 'primary'} disabled={asked} onClick={choose}>
      {asked ? 'Pedido feito' : `${action} ${plan.label}`}</button>}
  </li>
}

/** O que foi combinado só com esta empresa: proposta nova ou renovação do sob medida que ela já tem. */
function OfferCard({ offer, asked, renew, admin, choose }: {
  offer: NonNullable<PlansView['offer']>; asked: boolean; renew: boolean; admin: boolean; choose: () => void
}) {
  return <section className="plan-card plan-offer" aria-label="Proposta para a sua empresa">
    <div><span className="plan-tag">{renew ? 'Seu plano' : 'Feito para a sua empresa'}</span>
      <h2>{offer.label}</h2>
      <p className="plan-price"><strong>{money.format(offer.price_cents / 100)}</strong> por mês</p></div>
    <ul>
      <li><Check size={15} /> {offer.own_key ? 'IA com a sua própria chave, sem créditos inclusos' : `${number.format(offer.monthly_credits)} créditos por mês, cerca de ${about(offer.replies)} respostas`}</li>
      <li><Check size={15} /> {people(offer.users)}</li>
      <li><Check size={15} /> Até {number.format(offer.bots)} {offer.bots === 1 ? 'bot' : 'bots'}</li>
      <li><Check size={15} /> {offer.machines === 1 ? '1 computador, com 1 bot navegando por vez' : `${number.format(offer.machines)} bots navegando ao mesmo tempo`}</li>
      {offer.notes && <li><Check size={15} /> <span className="plan-notes">{offer.notes}</span></li>}
    </ul>
    {admin && <button className={asked ? 'secondary' : 'primary'} disabled={asked} onClick={choose}>{asked ? 'Pedido feito' : renew ? 'Renovar' : 'Aceitar proposta'}</button>}
  </section>
}

/** O plano que a pessoa vai confirmar: um dos fixos ou o sob medida. */
interface Choice { id: PlanForSale['id'] | 'custom'; label: string; price: number; users: number | null; bots: number; credits: number; ownKey: boolean }

function EnterpriseCard({ view, ownKey }: { view: PlansView; ownKey: boolean }) {
  const { enterprise } = view
  return <li className="plan-card enterprise">
    <h2>Enterprise</h2>
    <p className="muted">Para empresas com várias áreas</p>
    <p className="plan-price">A partir de <strong>{money.format((ownKey ? enterprise.own_key_cents : enterprise.price_cents) / 100)}</strong> por mês, mais implantação</p>
    <ul>
      <li><Check size={15} /> {ownKey ? 'IA local ou chave própria' : `${number.format(enterprise.monthly_credits)} créditos por mês`}</li>
      <li><Check size={15} /> A partir de {enterprise.users} pessoas</li>
      <li><Check size={15} /> Bots ilimitados</li>
      <li><Check size={15} /> {enterprise.machines} computadores sempre ligados</li>
      <li><Check size={15} /> Infraestrutura dedicada ou no seu servidor</li>
      <li><Check size={15} /> Integrações e prazos de atendimento em contrato</li>
    </ul>
    <a className="secondary" target="_blank" rel="noreferrer"
      href={talk(view.contact, `Oi! Tenho interesse no plano Enterprise ${ownKey ? 'com chave própria' : 'com IA inclusa'}.`)}>Falar no WhatsApp</a>
  </li>
}

/** Os planos à venda, o de hoje e o pedido aberto. Também aparece quando o teste acaba. */
export function PlansPanel({ user }: { user: User }) {
  const [view, setView] = useState<PlansView | null>(null)
  const [chosen, setChosen] = useState<Choice | null>(null)
  // Começa na versão da empresa; a pessoa pode trocar.
  const [picked, setPicked] = useState<boolean | null>(null)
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
  const ownKey = picked ?? (order?.own_key || view?.current.own_key || false)
  const link = order ? order.link : user.plan_status === 'active' ? '' : user.payment_link
  return <div className="plans-panel" ref={loader}>
    {error && !chosen && <p className="feedback" role="alert">{error}</p>}
    {!view ? !error && <p className="loading" role="status">Carregando planos…</p> : <>
      {view.paid && <p className="plan-now" role="status"><strong>Pagamento confirmado: plano {view.paid.label}</strong>
        <span>O plano já vale para a sua empresa. <button className="text-button" onClick={() => window.location.reload()}>Continuar</button></span></p>}
      {!view.paid && trial && user.trial_ends_at && <p className="plan-now"><strong>{trialDays(user.trial_ends_at) > 0 ? `Teste grátis: ${trialLeft(user.trial_ends_at)}` : 'Seu teste grátis acabou'}</strong>
        <span>{trialDays(user.trial_ends_at) > 0 ? `Vai até ${day.format(new Date(user.trial_ends_at))}, sem cartão. Escolha um plano para continuar depois.` : 'Escolha um plano para os bots voltarem.'}</span></p>}
      {!trial && !view.current.for_sale && <p className="plan-now"><strong>Seu plano hoje: {view.current.label}</strong>
        <span>Combinado direto com a ZaiZai: {view.current.price_cents ? `${money.format(view.current.price_cents / 100)} por mês, ` : ''}{number.format(view.current.monthly_credits)} créditos por mês, {people(view.current.users).toLowerCase()} e até {number.format(view.current.bots)} bots. Ele continua valendo até você trocar.</span></p>}
      {admin && (order || link) && <section className="plan-order" aria-label="Pagamento do plano">
        {order?.state === 'pending' && <OrderWatch reload={async () => setView(await billingApi.plans())} />}
        {order && <h2>Plano {order.label} · {money.format(order.price_cents / 100)} por mês <span className={`order-state ${order.state}`}>{orderStates[order.state]}</span></h2>}
        {order?.state === 'expired' ? <p>Este pedido passou de 7 dias sem pagamento. Escolha o plano de novo para continuar.</p>
          : order && (order.pix || view.pix) ? <PixPayment pix={order.pix} />
          : link ? <><Payment link={link} />
            <p className="muted">O plano muda quando o pagamento for confirmado. Seus bots e conversas continuam iguais.</p></>
            : <p>Recebemos o seu pedido. O link de pagamento aparece aqui assim que for criado, e nada muda até você pagar.</p>}
        {order && <button className="text-button" disabled={busy} onClick={() => void run(billingApi.cancelPlan)}>Cancelar pedido</button>}
      </section>}
      {view.offer && <OfferCard offer={view.offer} admin={admin} renew={view.renew}
        asked={order?.plan === 'custom' && order.state === 'pending'} choose={() => {
          const { label, price_cents: price, users, bots, monthly_credits: credits, own_key } = view.offer!
          setError('')
          setChosen({ id: 'custom', label, price, users, bots, credits, ownKey: own_key })
        }} />}
      <div className="plan-versions" role="group" aria-label="Versão do plano">{versions.map(version => <button key={version.label} type="button"
        aria-pressed={ownKey === version.ownKey} onClick={() => setPicked(version.ownKey)}>{version.label}</button>)}</div>
      <ul className="plan-cards">{view.plans.map(plan => <PlanCard key={plan.id} plan={plan} view={view} ownKey={ownKey} trial={trial} active={user.plan_status === 'active'} admin={admin}
        choose={() => { setError(''); setChosen({ ...plan, price: planPrice(plan, ownKey), credits: plan.monthly_credits, ownKey }) }} />)}
        <EnterpriseCard view={view} ownKey={ownKey} /></ul>
      <p className="muted">{ownKey
        ? 'É o mesmo ZaiZai. O preço cobre a plataforma, e você paga o consumo direto ao seu provedor (OpenAI, Gemini, Claude ou Grok) ou usa IA local. Quem administra conecta a chave em Integrações, e ela vale para a equipe e os espaços de trabalho. Ligação de voz com o bot usa créditos extras.'
        : `Uma resposta comum gasta cerca de ${number.format(Math.max(1, view.per_reply))} créditos. Tarefas longas no navegador gastam mais. Se precisar, dá para comprar créditos extras em Uso e limites.`}</p>
      <section className="plan-extras" aria-label="Adicionais mensais">
        <h2>Adicionais mensais</h2>
        <p className="muted">Para qualquer plano. Peça pelo WhatsApp e a gente libera.</p>
        <ul>{view.extras.map(extra => <li key={extra.label}><span>{extra.label}</span><strong>{money.format(extra.price_cents / 100)}</strong></li>)}</ul>
        <a className="text-button" target="_blank" rel="noreferrer" href={talk(view.contact, 'Oi! Quero contratar um adicional para o meu plano no ZaiZai.')}>Pedir um adicional</a>
      </section>
      <p className="muted">Sua empresa tem de 11 a 49 pessoas? <a target="_blank" rel="noreferrer"
        href={talk(view.contact, `Oi! Minha empresa tem entre 11 e 49 pessoas. Quero uma proposta ${ownKey ? 'com chave própria' : 'com IA inclusa'}.`)}>Peça uma proposta</a>.</p>
      {!admin && <p className="muted">Quem administra a empresa pode trocar o plano.</p>}
    </>}
    {chosen && <Modal label={`Confirmar plano ${chosen.label}`} onClose={() => { if (!busy) setChosen(null) }}>
      <header><h2>Confirmar plano {chosen.label}</h2></header>
      {error && <p className="feedback" role="alert">{error}</p>}
      <dl className="order-summary">
        <div><dt>Valor</dt><dd>{money.format(chosen.price / 100)} por mês</dd></div>
        <div><dt>Inclui</dt><dd>{people(chosen.users)}, até {number.format(chosen.bots)} bots e {chosen.ownKey ? 'nenhum crédito: a IA roda com a sua chave' : `${number.format(chosen.credits)} créditos por mês`}</dd></div>
        <div><dt>Versão</dt><dd>{chosen.ownKey ? 'Com minha chave de IA' : 'Com IA inclusa'}</dd></div>
        <div><dt>Pagamento</dt><dd>{view?.pix ? 'Pix, com o QR code que aparece depois de confirmar' : 'Pelo link que aparece depois de confirmar'}</dd></div>
      </dl>
      <p className="muted">Nada é cobrado agora. O plano muda só quando o pagamento for confirmado, e você pode cancelar o pedido antes disso.</p>
      <div className="bot-delete-actions">
        <button className="secondary" disabled={busy} onClick={() => setChosen(null)}>Voltar</button>
        <button className="primary" autoFocus disabled={busy} onClick={() => void run(() => billingApi.orderPlan(chosen.id, chosen.ownKey))}>{busy ? 'Enviando…' : 'Confirmar pedido'}</button>
      </div>
    </Modal>}
  </div>
}

export function PlansPage({ user }: { user: User }) {
  return <section className="list-page plans-page">
    <h1>Planos</h1>
    <p className="page-intro">Preço por equipe, não por pessoa. Troque quando quiser.</p>
    <PlansPanel user={user} />
  </section>
}
