import { request } from './api'
import type { ApprovalItem } from './approvalsApi'

export interface Connection {
  bot_id: string; bot_name: string; app: string; name: string
  status: 'new' | 'connected' | 'needs_login' | 'down'
  since: string; checked_at: string; waiting: number | null; asked: boolean
  space_id: string | null; space: string | null
}
export interface Today {
  waiting_conversations: number | null
  waiting_checked_at: string | null
  pending_approvals: number
  /** Os primeiros pedidos do espaço aberto. O resto fica em Aprovações. */
  ready: ApprovalItem[]
  drafts_approved: number
  drafts_edited: number
  connections: Connection[]
  choose_company: boolean
  checklist: { id: 'company' | 'whatsapp' | 'approval'; done: boolean }[]
}

const path = (item: Connection) => `/connections/${item.bot_id}/${item.app}`

export const todayApi = {
  get: (signal?: AbortSignal) => request<Today>('/dashboard/today', { signal }),
  /** Passa a acompanhar o WhatsApp do bot, antes de a pessoa ler o QR code. */
  follow: (botId: string) => request<void>(`/connections/${botId}/whatsapp`, { method: 'PUT' }),
  /** A pessoa leu o QR code: acompanha e confere agora. */
  confirmWhatsApp: async (botId: string) => {
    await request<void>(`/connections/${botId}/whatsapp`, { method: 'PUT' })
    await request<void>(`/connections/${botId}/whatsapp/check`, { method: 'POST' })
  },
  checkNow: (item: Connection) => request<void>(`${path(item)}/check`, { method: 'POST' }),
  forget: (item: Connection) => request<void>(path(item), { method: 'DELETE' }),
}
