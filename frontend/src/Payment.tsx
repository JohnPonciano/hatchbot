import { ArrowRight, Copy } from 'lucide-react'
import { useState } from 'react'
import type { Pix } from './billingApi'
import './trial.css'

/** QR code e código do pedido. Enquanto a tela estiver aberta, `reload` descobre o pagamento. */
export function PixPayment({ pix, reload }: { pix: Pix | null; reload: () => Promise<void> }) {
  const [watch] = useState(() => (element: HTMLDivElement | null) => {
    if (!element) return
    const timer = window.setInterval(() => { if (!document.hidden) void reload().catch(() => {}) }, 5000)
    return () => window.clearInterval(timer)
  })
  return <div className="pix-pay" ref={watch}>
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
