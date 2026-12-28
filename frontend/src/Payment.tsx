import { ArrowRight, Copy } from 'lucide-react'
import { useState } from 'react'
import './trial.css'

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
