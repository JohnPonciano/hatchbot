import { useState } from 'react'
import { billingApi, orderStates } from './billingApi'
import type { PlatformOrders } from './billingApi'
import type { Run } from './PlatformShared'
import './plans.css'

const money = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' })
const when = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'short' })

/** Pedidos de plano e de créditos sem pagamento, e o link de pagamento de cada item. */
export function PlatformOrdersView({ run }: { run: Run }) {
  const [data, setData] = useState<PlatformOrders | null>(null)
  const [links, setLinks] = useState<Record<string, string>>({})
  const [failed, setFailed] = useState(false)
  const load = async () => {
    const found = await billingApi.orders()
    setData(found)
    setLinks(found.links)
  }
  const [loader] = useState(() => (element: HTMLDivElement | null) => { if (element) void load().catch(() => setFailed(true)) })
  return <div ref={loader}>
    {!data ? <p className="loading" role="status">{failed ? 'Não consegui carregar os pedidos. Abra a aba de novo.' : 'Carregando pedidos…'}</p> : <>
      {data.bank && <p className={data.bank.ok ? 'muted' : 'feedback'} role="status">{data.bank.ok
        ? data.bank.env === 'sandbox' ? 'Pix do C6 em teste: só a sua empresa vê o QR code, e nada é cobrado de verdade.' : 'Pix do C6 ligado: o pagamento libera o pedido sozinho.'
        : `Pix do C6 com problema. ${data.bank.error}`} Conferido em {when.format(new Date(data.bank.checked_at))}.</p>}
      {data.reviews.length > 0 && <section className="platform-section">
        <h2>Pix para conferir</h2>
        <p className="muted">O dinheiro entrou e nada foi liberado. Acerte com a empresa: mude o plano na ficha dela ou devolva pelo app do C6.</p>
        <ul className="item-list">{data.reviews.map(item => <li key={item.txid} className="list-item">
          <div className="platform-user-info"><strong>{item.company} · {money.format(item.price_cents / 100)}</strong>
            <small>{item.note} · {when.format(new Date(item.checked_at))} · {item.txid}</small></div>
          <button className="secondary small" onClick={() => void run(async () => { await billingApi.resolvePix(item.txid); await load() }, 'Pix resolvido.')}>Já resolvi</button>
        </li>)}</ul>
      </section>}
      {data.orders.length === 0 ? <p className="usage-empty">Nenhum pedido esperando pagamento.</p>
        : <ul className="item-list">{data.orders.map(order => <li key={order.id} className="list-item">
          <div className="platform-user-info">
            <strong>{order.company} · {order.kind === 'plan' ? `Plano ${order.label}` : order.label} · {money.format(order.price_cents / 100)}</strong>
            <small>{order.person ?? 'Sem pessoa'}{order.email && ` · ${order.email}`} · {when.format(new Date(order.created_at))} · {orderStates[order.state]}</small>
          </div>
          <button className="secondary small" onClick={() => {
            if (window.confirm(`Confirmar que ${money.format(order.price_cents / 100)} de ${order.company} foi pago? ${order.kind === 'plan' ? 'O plano muda na hora.' : 'Os créditos entram na hora.'}`)) {
              void run(async () => { await billingApi.confirmOrder(order); await load() }, 'Pagamento confirmado.')
            }
          }}>Confirmar pagamento</button>
        </li>)}</ul>}
      <section className="platform-section">
        <h2>Links de pagamento</h2>
        <p className="muted">Crie um link por item no seu meio de pagamento (Asaas, Pagar.me, Mercado Pago) e cole aqui, ou cole um Pix copia e cola. O cliente recebe o link assim que confirma o pedido.</p>
        <form className="platform-links" onSubmit={event => {
          event.preventDefault()
          void run(async () => { await billingApi.saveLinks(links); await load() }, 'Links de pagamento salvos.')
        }}>
          {Object.entries(data.items).map(([item, label]) => <label key={item}>{label}
            <input value={links[item] ?? ''} maxLength={1000} placeholder="https://… ou o código Pix" onChange={event => setLinks({ ...links, [item]: event.target.value })} /></label>)}
          <button className="secondary">Salvar links</button>
        </form>
      </section>
    </>}
  </div>
}
