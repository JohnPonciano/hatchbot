import { request } from './api'
import type { Bot, BotInput } from './api'

/** Ficha da empresa: o que todos os bots, de todas as pessoas, sabem do negócio. */
export type Sells = '' | 'products' | 'services' | 'both'
export type Place = '' | 'online' | 'onsite' | 'both'
export interface CompanyProfile {
  name: string; sells: Sells; segment: string; about: string; hours: string; contact: string; services: string; visit_length: string; visit_place: Place; cancel_rule: string; booking: string; delivery: string; faq: string; tone: string; manager: string
}
export interface CompanyCard { profile: CompanyProfile; filled: boolean; can_edit: boolean }
/** Uma das fichas. `id` nulo é a principal, dos bots pessoais e dos espaços sem outra escolha. */
export interface CompanyCardItem { id: string | null; profile: CompanyProfile; spaces: { id: string; name: string }[] }
export interface TeamSuggestion { role: string; why: string; picked: boolean; bot: BotInput }

export const companyApi = {
  card: () => request<CompanyCard>('/company/profile'),
  saveCard: (body: CompanyProfile) => request<void>('/company/profile', { method: 'PUT', body }),
  cards: () => request<{ can_edit: boolean; cards: CompanyCardItem[] }>('/company/profiles'),
  /** `new` cria outra ficha. Devolve o id dela. */
  putCard: async (id: string | null, body: CompanyProfile) => {
    if (id === 'new') return (await request<{ id: string }>('/company/profiles', { method: 'POST', body })).id
    await request<void>(id ? `/company/profiles/${id}` : '/company/profile', { method: 'PUT', body })
    return id
  },
  removeCard: (id: string) => request<void>(`/company/profiles/${id}`, { method: 'DELETE' }),
  draftCard: (site: string, notes: string, sells: Sells) =>
    request<CompanyProfile>('/company/profile/draft', { method: 'POST', body: { site, notes, sells } }),
  /** Ferramentas do catálogo que mais servem ao ramo, da mais útil para a menos. */
  tools: () => request<string[]>('/company/tools'),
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
