import { request } from './api'
import type { JsonRecord } from './readable'

export interface ApprovalItem {
  id: string
  kind: 'draft_reply' | 'followup' | 'action' | 'access' | 'routine'
  action: string
  bot: { id: string | null; name: string }
  space: string | null
  channel: 'whatsapp' | 'instagram' | 'email' | 'app'
  title: string
  body: string
  why: string
  editable: boolean
  tool: string | null
  server: string | null
  arguments: JsonRecord | null
  need: 'permission' | 'confirm' | 'login' | null
  /** App de mensagem: aprovar libera só este texto ou passo. */
  single?: boolean
  service: string | null
  customer: string | null
  run_at: string | null
  urgency: 'high' | 'normal'
  created_at: string
}
export interface ApprovalPage { total: number; items: ApprovalItem[]; next_cursor: string | null }
export interface Send {
  id: string; bot_name: string; space: string | null; recipient: string; body: string
  status: 'queued' | 'sending' | 'sent' | 'unconfirmed' | 'uncertain' | 'failed'
  reason: string | null; approved_by: string | null; created_at: string; updated_at: string
}
export type ApprovalDecision = 'approve' | 'edit' | 'reject'

export const approvalsApi = {
  sends: (cursor?: string) =>
    request<{ items: Send[]; next_cursor: string | null }>(`/approvals/inbox/sends${cursor ? `?cursor=${cursor}` : ''}`),
  list: (cursor?: string, signal?: AbortSignal) =>
    request<ApprovalPage>(`/approvals/inbox${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ''}`, { signal }),
  decide: (id: string, decision: ApprovalDecision, editedBody?: string) =>
    request<{ id: string; status: string; note?: string | null; connect?: Parameters<typeof import('./pluginApps').loginUrl>[0] }>(
      `/approvals/inbox/${id}/decision`, { method: 'POST', body: { decision, ...(editedBody ? { edited_body: editedBody } : {}) } }),
}
