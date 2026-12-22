import { request } from './api'

export interface Space { id: string; name: string; bots: number; members: string[]; member: boolean; can_manage: boolean }
export interface Colleague { id: string; name: string; email: string }
export interface SpaceList { spaces: Space[]; people: Colleague[] }

export const spacesApi = {
  list: () => request<SpaceList>('/spaces'),
  create: (name: string, members: string[]) => request<{ id: string }>('/spaces', { method: 'POST', body: { name, members } }),
  update: (id: string, name: string, members: string[]) =>
    request<void>(`/spaces/${id}`, { method: 'POST', body: { name, members } }),
  remove: (id: string) => request<void>(`/spaces/${id}/delete`, { method: 'POST' }),
  open: (id: string | null) => request<void>('/spaces/open', { method: 'POST', body: { space_id: id } }),
  transfer: (botId: string, spaceId: string | null, mode: 'copy' | 'move') =>
    request<{ id: string }>('/spaces/transfer', { method: 'POST', body: { bot_id: botId, space_id: spaceId, mode } }),
}
