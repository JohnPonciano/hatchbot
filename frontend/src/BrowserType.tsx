import { CornerDownLeft, Delete } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import './browserType.css'

/** O que a página aberta pede agora: um login neste endereço, ou texto no campo tocado. */
export type PageForm = { site: string | null; field: { label: string; secret: boolean; digits: boolean } | null }

export function readForm(value: object): PageForm {
  const { site, field } = value as Record<string, unknown>
  const at = typeof field === 'object' && field !== null ? field as Record<string, unknown> : null
  return {
    site: typeof site === 'string' && site ? site : null,
    field: at && { label: typeof at.label === 'string' ? at.label : '', secret: at.secret === true, digits: at.digits === true },
  }
}

/** Abre o teclado do celular: o navegador do bot é uma imagem, e imagem não chama teclado. */
export function TypeBar({ field, send }: { field: PageForm['field']; send: (event: object) => void }) {
  const [text, setText] = useState('')
  const where = field?.label || 'campo selecionado'

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (text) send({ type: 'text', text })
    else send({ type: 'key', key: 'Enter' })
    setText('')
  }

  return <form className="browser-type" onSubmit={submit} autoComplete="off">
    <input aria-label={`Escrever em ${where}`} placeholder={field ? `Escrever em ${where}` : 'Toque num campo da página e escreva aqui'}
      type={field?.secret ? 'password' : 'text'} inputMode={field?.digits ? 'numeric' : 'text'} value={text} maxLength={4000}
      autoComplete="off" autoCapitalize="none" autoCorrect="off" spellCheck={false} onChange={event => setText(event.target.value)} />
    <button className="primary small">{text ? 'Escrever' : <><CornerDownLeft size={15} aria-hidden="true" /> Enter</>}</button>
    <button type="button" className="icon-button" title="Apagar" aria-label="Apagar na página" onClick={() => send({ type: 'key', key: 'Backspace' })}><Delete size={18} /></button>
  </form>
}
