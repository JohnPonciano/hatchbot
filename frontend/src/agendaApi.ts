import { request } from './api'

export type Place = 'presencial' | 'online' | 'cliente'
export interface AgendaService { name: string; minutes: number; place: Place }
export interface AgendaWindow { day: number; start: string; end: string }
export interface AgendaRules {
  services: AgendaService[]; windows: AgendaWindow[]
  buffer: number; notice_hours: number; ahead_days: number
  timezone: string; address: string; cancel: string; invite: boolean
}
export interface AgendaInfo {
  saved: boolean; rules: AgendaRules; connected: boolean; email: string | null
  bots: { id: string; name: string }[]
  reminder: { goal: string; at: string; on: boolean }
}
export interface FreeDay { data: string; dia: string; livres: string[] }
interface Asked { rules: AgendaRules; service: string; client: string; email: string }

export const agendaApi = {
  get: () => request<AgendaInfo>('/agenda'),
  save: (body: AgendaRules) => request<void>('/agenda', { method: 'PUT', body }),
  /** Só lê a agenda: nada é marcado nem enviado. */
  hours: ({ rules, service }: Asked) =>
    request<{ connected: boolean; days: FreeDay[] }>('/agenda/simulate', { method: 'POST', body: { rules, service } }),
  rehearse: ({ client, ...asked }: Asked, moment: string) =>
    request<{ connected: boolean; notice: string; message: string }>('/agenda/simulate', {
      method: 'POST', body: { ...asked, moment, ...(client.trim() ? { client } : {}) },
    }),
  remind: (botId: string, goal: string, at: string) => request<unknown>('/routines', {
    method: 'POST', body: { bot_id: botId, action: 'run_goal', goal, interval_minutes: 1440, at },
  }),
}
