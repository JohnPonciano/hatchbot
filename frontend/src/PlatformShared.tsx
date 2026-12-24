import { Copy } from 'lucide-react'
import { useState } from 'react'
import type { ApprovedSignup, PlanStatus } from './api'

export const number = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 0 })
export const money = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' })
export const when = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'short' })
export const day = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short' })

export type Run = (work: () => Promise<unknown>, done: string) => Promise<void>

export const actions: Record<string, string> = {
  'company.created': 'Criou a empresa',
  'company.renamed': 'Renomeou a empresa',
  'company.notes': 'Editou as anotações',
  'company.invite': 'Convidou para a empresa',
  'company.sessions_ended': 'Desconectou a empresa',
  'company.suspended': 'Suspendeu a empresa',
  'company.reactivated': 'Reativou a empresa',
  'company.plan': 'Mudou a franquia',
  'company.billing': 'Mudou o teste ou o pagamento',
  'company.access_started': 'Acessou a empresa como super admin',
  'credits.grant': 'Liberou créditos',
  'user.enabled': 'Reativou o usuário',
  'user.disabled': 'Desativou o usuário',
  'user.role': 'Mudou o papel',
  'user.platform_admin': 'Tornou super admin',
  'user.platform_member': 'Tirou o super admin',
  'user.sessions_ended': 'Desconectou o usuário',
  'user.impersonated': 'Entrou como o usuário',
  'bot.login_saved': 'Guardou um login de site',
  'bot.login_deleted': 'Apagou um login de site',
  'signup.approved': 'Aprovou o cadastro',
  'signup.rejected': 'Recusou o cadastro',
  'announcement.created': 'Publicou um aviso',
  'announcement.ended': 'Encerrou um aviso',
  workspace_created: 'Workspace criado',
  invite_created: 'Convite criado',
  invite_accepted: 'Convite aceito',
  invite_revoked: 'Convite revogado',
  member_enabled: 'Pessoa reativada',
  member_disabled: 'Pessoa desativada',
  external_ai_enabled: 'Liberou IA externa',
  external_ai_disabled: 'Bloqueou IA externa',
  'credits.pack': 'Compra de créditos',
  'credits.settings': 'Ajuste de créditos',
  'settings.workstation_default_agent': 'Mudou o agente padrão dos bots',
  'settings.signup_requests_enabled': 'Mudou o pedido de acesso pelo site',
  'settings.registration_enabled': 'Mudou o cadastro automático',
  'settings.voice_enabled': 'Mudou a voz',
  'settings.workstation_enabled': 'Mudou a máquina de desenvolvimento',
  'settings.email_provider': 'Mudou o provedor de e-mail',
  'settings.mail_from': 'Mudou o remetente de e-mail',
  'settings.public_url': 'Mudou a URL pública do app',
  'settings.voice_max_seconds': 'Mudou o limite de voz',
  'settings.voice_call_max_minutes': 'Mudou o limite de ligação',
  'settings.workstation_job_timeout': 'Mudou o timeout do agente de código',
  'settings.llm_timeout': 'Mudou o timeout da IA',
  'settings.credit_unit_usd': 'Mudou o custo por crédito',
  'settings.daily_cost_alert_usd': 'Mudou o aviso de custo diário',
}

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
