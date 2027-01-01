import { Coins, PackagePlus } from 'lucide-react'
import { useState } from 'react'
import { api, errorMessage } from './api'
import type { CreditStatus } from './api'
import { billingApi, orderStates } from './billingApi'
import { OrderWatch, Payment, PixPayment } from './Payment'
import { Modal } from './Spaces'
import './plans.css'

const number = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 0 })
const money = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' })
const date = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short' })
type Item = CreditStatus['catalog'][number]

/** Créditos extras: escolher, conferir, confirmar. Um pedido sem pagamento pode ser cancelado. */
export function CreditPacks({ status, reload }: { status: CreditStatus; reload: () => Promise<void> }) {
  const [chosen, setChosen] = useState<Item | null>(null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const perReply = status.tiers.find(tier => tier.id === 'equilibrado')?.per_reply || 1
  const run = async (action: () => Promise<string>) => {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      setNotice(await action())
      setChosen(null)
      await reload()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }
  const active = status.packs.filter(pack => pack.state === 'paid' && pack.used < pack.credits)
  const orders = status.packs.filter(pack => pack.state !== 'paid')

  return <div className="credit-packs">
    {status.admin && orders.some(pack => pack.state === 'pending') && <OrderWatch reload={reload} />}
    <h2><Coins size={16} /> Créditos extras</h2>
    <p className="usage-empty">Usados só quando o seu plano chega ao limite. Valem 90 dias.</p>
    {active.length > 0 && <ul className="credit-pack-list">{active.map(pack => <li key={pack.id}>
      <strong>{pack.label}</strong>
      <span>Restam {number.format(pack.credits - pack.used)} · Pago</span>
      {pack.expires_at && <small>Vale até {date.format(new Date(pack.expires_at))}</small>}
    </li>)}</ul>}
    {status.admin && orders.length > 0 && <ul className="pack-orders" aria-label="Pedidos de créditos">{orders.map(pack => {
      const link = status.catalog.find(item => item.sku === pack.sku)?.link
      return <li key={pack.id}>
        <strong>{pack.label} · {money.format(pack.price_cents / 100)}</strong>
        <small className="muted">Pedido em {date.format(new Date(pack.created_at))}</small>
        <span className={`order-state ${pack.state}`}>{orderStates[pack.state]}</span>
        {pack.state === 'pending' && <>
          {pack.pix || status.pix ? <PixPayment pix={pack.pix ?? null} />
            : link ? <Payment link={link} /> : <small className="muted">O link de pagamento aparece aqui assim que for criado.</small>}
          <button className="text-button" disabled={busy} onClick={() => void run(async () => {
            await billingApi.cancelPack(pack.id)
            return 'Pedido cancelado. Nada foi cobrado.'
          })}>Cancelar pedido</button></>}
      </li>
    })}</ul>}
    {status.admin ? <div className="credit-catalog">{status.catalog.map(item => <button key={item.sku} className="secondary"
      disabled={busy} onClick={() => { setError(''); setNotice(''); setChosen(item) }}>
      <PackagePlus size={15} /> {item.label} · {money.format(item.price_cents / 100)}
    </button>)}</div> : <p className="usage-empty">Peça para quem administra a empresa comprar créditos extras.</p>}
    {error && !chosen && <p className="feedback" role="alert">{error}</p>}
    {notice && <p role="status" className="credit-notice">{notice}</p>}
    {chosen && <Modal label="Confirmar compra de créditos" onClose={() => { if (!busy) setChosen(null) }}>
      <header><h2>Confirmar compra</h2></header>
      {error && <p className="feedback" role="alert">{error}</p>}
      <dl className="order-summary">
        <div><dt>Item</dt><dd>{chosen.label}, cerca de {number.format(chosen.credits / perReply)} respostas</dd></div>
        <div><dt>Valor</dt><dd>{money.format(chosen.price_cents / 100)}, uma vez só</dd></div>
        <div><dt>Pagamento</dt><dd>{status.demo ? 'Demonstração: entra pago, sem cobrança' : status.pix ? 'Pix, com o QR code que aparece depois de confirmar' : 'Pelo link que aparece depois de confirmar'}</dd></div>
        <div><dt>Condições</dt><dd>Os créditos entram quando o pagamento for confirmado e valem 90 dias. Não renova sozinho. Sem pagamento, o pedido expira em 7 dias.</dd></div>
      </dl>
      <div className="bot-delete-actions">
        <button className="secondary" disabled={busy} onClick={() => setChosen(null)}>Voltar</button>
        <button className="primary" autoFocus disabled={busy} onClick={() => void run(async () => {
          const pack = await api.buyPack(chosen.sku)
          return pack.pending ? 'Pedido feito. Os créditos entram quando o pagamento for confirmado.' : `${chosen.label} liberados. Valem por 90 dias.`
        })}>{busy ? 'Enviando…' : 'Confirmar compra'}</button>
      </div>
    </Modal>}
  </div>
}
