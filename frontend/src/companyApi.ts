import { request } from './api'
import type { Bot, BotInput } from './api'

/** Ficha da empresa: o que todos os bots, de todas as pessoas, sabem do negócio. */
export type Sells = '' | 'products' | 'services' | 'both'
export interface CompanyProfile {
  name: string; sells: Sells; segment: string; about: string; hours: string; contact: string; services: string; booking: string; delivery: string; faq: string; tone: string; manager: string
}
export interface CompanyCard { profile: CompanyProfile; filled: boolean; can_edit: boolean }
export interface TeamSuggestion { role: string; why: string; picked: boolean; bot: BotInput }

export const companyApi = {
  card: () => request<CompanyCard>('/company/profile'),
  saveCard: (body: CompanyProfile) => request<void>('/company/profile', { method: 'PUT', body }),
  draftCard: (site: string, notes: string, sells: Sells) =>
    request<CompanyProfile>('/company/profile/draft', { method: 'POST', body: { site, notes, sells } }),
  team: () => request<TeamSuggestion[]>('/company/team'),
  /** A mesma `key` devolve a equipe já criada: clique duplo ou conexão que caiu não duplica. */
  createTeam: (bots: BotInput[], key: string) =>
    request<Bot[]>('/company/team', { method: 'POST', body: { bots, idempotency_key: key } }),
  firstReply: (botId: string, message: string, note: string) =>
    request<{ summary: string; draft: string }>('/company/first-reply', { method: 'POST', body: { bot_id: botId, message, note } }),
  keepReply: (botId: string, message: string, draft: string, edited: boolean) =>
    request<void>('/company/first-reply/keep', { method: 'POST', body: { bot_id: botId, message, draft, edited } }),
  dailyRoutine: (botId: string, goal: string) => request<void>('/routines', {
    method: 'POST', body: { bot_id: botId, action: 'run_goal', goal, interval_minutes: 1440, at: '08:00' },
  }),
}
