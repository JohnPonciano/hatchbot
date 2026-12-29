import { Copy } from 'lucide-react'
import { useState } from 'react'
import type { ApprovedSignup, PlanStatus } from './api'

export const number = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 0 })
export const money = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' })
export const when = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'short' })
export const day = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short' })

export type Run = (work: () => Promise<unknown>, done: string) => Promise<void>

/** Situação do teste ou do pagamento, em poucas palavras. */
export function billingLabel({ plan_status: status, trial_ends_at: end }: { plan_status: PlanStatus; trial_ends_at: string | null }): string {
  if (status === 'trial' && end) return new Date(end) > new Date() ? `teste até ${day.format(new Date(end))}` : `teste acabou em ${day.format(new Date(end))}`
  return status === 'past_due' ? 'pagamento atrasado' : status === 'cancelled' ? 'cancelada' : 'ativa'
}

/** "há 5 min", "há 3 dias"... para a última atividade. */
export function ago(value: string | null | undefined): string {
  if (!value) return 'nunca'
  const seconds = (Date.now() - new Date(value).getTime()) / 1000
  if (seconds < 90) return 'agora há pouco'
  if (seconds < 3600) return `há ${Math.round(seconds / 60)} min`
  if (seconds < 86400) return `há ${Math.round(seconds / 3600)} h`
  if (seconds < 86400 * 45) return `há ${Math.round(seconds / 86400)} dias`
  return `em ${day.format(new Date(value))}`
}

/** Baixa uma planilha CSV (separador ;, como o Excel em português abre direto). */
export function downloadCsv(name: string, header: string[], rows: (string | number | boolean | null | undefined)[][]) {
  const cell = (value: string | number | boolean | null | undefined) => {
    const text = value === null || value === undefined ? '' : String(value)
    const safe = /^[=+\-@]/.test(text) ? `'${text}` : text
    return /[";\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe
  }
  const csv = '﻿' + [header, ...rows].map(row => row.map(cell).join(';')).join('\r\n')
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
  link.download = `${name}-${new Date().toISOString().slice(0, 10)}.csv`
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}

export function ApprovedNotice({ approved, onClose }: { approved: ApprovedSignup; onClose: () => void }) {
  const [copied, setCopied] = useState(false)
  return <div className="platform-approved" role="status">
    <p><strong>{approved.company}</strong>: convite criado para {approved.email}. {approved.emailed
      ? <>O provedor de e-mail aceitou o convite.</>
      : <>O envio por e-mail falhou ou está indisponível. Compartilhe este link com a pessoa.</>} Vale até {when.format(new Date(approved.expires_at))} e só aparece agora.</p>
    <div className="platform-approved-link">
      <input readOnly value={approved.link} aria-label="Link do convite" onFocus={event => event.target.select()} />
      <button className="secondary" type="button" onClick={() => {
        void navigator.clipboard?.writeText(approved.link).then(() => setCopied(true))
      }}><Copy size={15} /> {copied ? 'Copiado' : 'Copiar'}</button>
      <button className="text-button" type="button" onClick={onClose}>Fechar</button>
    </div>
  </div>
}
