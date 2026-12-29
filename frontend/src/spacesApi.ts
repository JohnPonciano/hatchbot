import { request } from './api'
import type { Bot, BotInput } from './api'
import type { TeamSuggestion } from './companyApi'

export interface Space { id: string; name: string; bots: number; members: string[]; member: boolean; can_manage: boolean }
export interface Colleague { id: string; name: string; email: string }
export interface SpaceList { spaces: Space[]; people: Colleague[] }

interface NewTeamInput { goal: string; bots: BotInput[]; idempotency_key: string; space_id?: string; card_id?: string | null; space?: { name: string; members: string[] } }

export const spacesApi = {
  /** Sugere os bots para o trabalho. Não cria nada. */
  planTeam: (goal: string, spaceId: string | null, cardId: string | null) =>
    request<TeamSuggestion[]>('/spaces/team/plan', { method: 'POST', body: { goal, space_id: spaceId, card_id: cardId } }),
  /** Cria o espaço, se for novo, com os bots dentro, e já o deixa aberto. */
  createTeam: (body: NewTeamInput) => request<{ space_id: string; bots: Bot[] }>('/spaces/team/create', { method: 'POST', body }),
  list: () => request<SpaceList>('/spaces'),
  create: (name: string, members: string[]) => request<{ id: string }>('/spaces', { method: 'POST', body: { name, members } }),
  update: (id: string, name: string, members: string[]) =>
    request<void>(`/spaces/${id}`, { method: 'POST', body: { name, members } }),
  remove: (id: string) => request<void>(`/spaces/${id}/delete`, { method: 'POST' }),
  open: (id: string | null) => request<void>('/spaces/open', { method: 'POST', body: { space_id: id } }),
  /** Qual empresa o espaço atende. Sem ficha, a principal. */
  chooseCard: (id: string, cardId: string | null) => request<void>('/spaces/card', { method: 'POST', body: { space_id: id, card_id: cardId } }),
  transfer: (botId: string, spaceId: string | null, mode: 'copy' | 'move') =>
    request<{ id: string }>('/spaces/transfer', { method: 'POST', body: { bot_id: botId, space_id: spaceId, mode } }),
}
