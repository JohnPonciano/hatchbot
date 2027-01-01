import { ArrowRight, Copy } from 'lucide-react'
import { useState } from 'react'
import type { Pix } from './billingApi'
import './trial.css'

/** Com um pedido em aberto, a tela descobre sozinha o código e o pagamento, mesmo se o banco falhar no meio. */
export function OrderWatch({ reload }: { reload: () => Promise<void> }) {
  const [watch] = useState(() => (element: HTMLSpanElement | null) => {
    if (!element) return
    const timer = window.setInterval(() => { if (!document.hidden) void reload().catch(() => {}) }, 5000)
    return () => window.clearInterval(timer)
  })
  return <span ref={watch} hidden />
}

/** QR code e código do pedido. */
export function PixPayment({ pix }: { pix: Pix | null }) {
  return <div className="pix-pay">
    {pix ? <><img src={pix.qr} alt="QR code do Pix" width={196} height={196} /><Payment link={pix.code} />
      <p className="muted" role="status">Esperando o pagamento. Assim que o Pix cair, libera sozinho.</p></>
      : <p className="loading" role="status">Gerando o seu Pix…</p>}
  </div>
}

/** Botão do link de pagamento, ou o código Pix para copiar. */
export function Payment({ link }: { link: string }) {
  const [copied, setCopied] = useState<boolean | null>(null)
  if (link.startsWith('https://')) {
    return <a className="primary plan-pay" href={link} target="_blank" rel="noreferrer">Ir para o pagamento <ArrowRight size={16} /></a>
  }
  return <div className="plan-code">
    <label className="hatch-label">Pix copia e cola
      <textarea readOnly rows={3} value={link} onFocus={event => event.target.select()} /></label>
    <button className="primary" onClick={() => {
      navigator.clipboard.writeText(link).then(() => setCopied(true), () => setCopied(false))
    }}><Copy size={16} /> {copied ? 'Código copiado' : 'Copiar código'}</button>
    {copied === false && <p className="muted" role="status">Não consegui copiar. Selecione o código acima e copie.</p>}
  </div>
}
