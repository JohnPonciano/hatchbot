import { request } from './api'

export type FollowupKind = 'payment' | 'back' | 'review'
export type StopReason = 'paid' | 'optout' | 'manual'
export interface FollowupInput { customer: string; kind: FollowupKind; texts: string[]; starts: string | null }
export interface FollowupPayload extends FollowupInput {
  action: 'followup_proposal'; status: 'proposed' | 'active' | 'cancelled'; bot_id: string | null
}
export interface CustomerFollowup {
  id: string; kind: FollowupKind; status: 'active' | 'done' | 'stopped'; stop_reason: string | null; attempts: number; total: number
  next_at: string; sent_at: string | null; bot_name: string; waiting: boolean
}
export interface Customer {
  id: string; name: string; blocked: boolean; followups: CustomerFollowup[]; mentions: { id: string; content: string }[]
  notes: { id: string; content: string; saved_by: string; expires_at: string }[]
}
export interface CustomerPage {
  items: Customer[]; keep_days: number; daily: number; used: number
  /** Clientes na empresa inteira, com os espaços. Só para quem administra, fora de um espaço. */
  everyone: number | null
}

export const customersApi = {
  list: () => request<CustomerPage>('/customers'),
  follow: ({ customer, kind, texts, starts }: FollowupInput, botId: string, messageId?: number) => request<void>('/followups', {
    method: 'POST', body: { customer, kind, texts, starts, bot_id: botId, message_id: messageId ?? null } }),
  cancel: (messageId: number) => request<void>(`/followups/proposals/${messageId}/cancel`, { method: 'POST' }),
  stop: (id: string, reason: StopReason) => request<void>(`/followups/${id}/stop`, { method: 'POST', body: { reason } }),
  allow: (id: string) => request<void>(`/customers/${id}/allow`, { method: 'POST' }),
  removeNote: (id: string) => request<void>(`/customers/notes/${id}`, { method: 'DELETE' }),
  forget: (id: string, memories: string[]) => request<void>(`/customers/${id}/forget`, { method: 'POST', body: { memories } }),
  forgetAll: (everyone: boolean) => request<void>(`/customers?everyone=${everyone}`, { method: 'DELETE' }),
  save: (keepDays: number, daily: number) => request<void>('/customers/settings', { method: 'PUT', body: { keep_days: keepDays, daily } }),
}
