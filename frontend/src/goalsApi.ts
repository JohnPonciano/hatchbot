import { request } from './api'

export type GoalState = 'on_track' | 'behind' | 'late' | 'reached' | 'ended' | 'soon' | 'unmeasured'
export interface Goal {
  id: string; title: string; unit: string; bot_id: string | null; bot_name: string | null
  target: number; start_value: number; current: number | null; source: string; next_step: string
  starts: string; due: string; days_left: number; measured_at: string | null; measured_by: string | null
  checked: boolean; state: GoalState; progress: number | null; expected: number | null
  current_text: string | null; target_text: string; behind_text: string | null
}
/** O que a tela manda ao criar ou editar. Datas em AAAA-MM-DD. */
export interface GoalInput {
  title: string; target: number; due: string; starts: string | null; unit: string; start_value: number
  current: number | null; source: string; next_step: string
}
export interface GoalPayload { action: 'goal_proposal'; status: 'proposed' | 'active' | 'cancelled'; goal: GoalInput; bot_id: string | null }
export interface NoticePayload {
  action: 'notice'; status: 'open' | 'dismissed'; topic: string; why: string; open: 'goals' | 'approvals' | 'replies'; bot_id: string | null
}
export type NoticeTopic = 'goal' | 'waiting' | 'approval' | 'idea'
export interface NoticePrefs {
  enabled: boolean; topics: NoticeTopic[]; late_percent: number; days: 'mon-fri' | 'mon-sat' | 'every'
  start_hour: number; end_hour: number; muted: string[]
}
export interface ImportItem { text: string; problem: string | null }

export const goalsApi = {
  list: () => request<Goal[]>('/goals'),
  create: (goal: GoalInput, botId: string | null, messageId?: number) =>
    request<Goal>('/goals', { method: 'POST', body: { ...goal, bot_id: botId, message_id: messageId ?? null } }),
  edit: (id: string, goal: GoalInput, botId: string | null) =>
    request<Goal>(`/goals/${id}`, { method: 'PUT', body: { ...goal, current: null, bot_id: botId } }),
  number: (id: string, current: number) => request<Goal>(`/goals/${id}/number`, { method: 'POST', body: { current } }),
  remove: (id: string) => request<void>(`/goals/${id}`, { method: 'DELETE' }),
  cancel: (messageId: number) => request<void>(`/goals/proposals/${messageId}/cancel`, { method: 'POST' }),
}

export const noticesApi = {
  prefs: () => request<NoticePrefs>('/notices/prefs'),
  save: (prefs: NoticePrefs) => request<NoticePrefs>('/notices/prefs', { method: 'PUT', body: prefs }),
  dismiss: (messageId: number) => request<void>(`/notices/${messageId}/dismiss`, { method: 'POST' }),
}

export const importApi = {
  preview: (text: string) => request<{ items: ImportItem[]; room: number }>('/memories/import/preview', { method: 'POST', body: { text } }),
  save: (facts: string[]) => request<{ saved: number }>('/memories/import', { method: 'POST', body: { facts } }),
}
