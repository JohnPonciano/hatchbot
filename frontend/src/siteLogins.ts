import { request } from './api'
import type { ApprovalStatus } from './api'

export interface SiteLogin { id: string; site: string; username: string; bot?: string }

export const siteLogins = {
  /** Guarda o login no cofre e continua a tarefa que pediu. A senha não volta em nenhuma resposta. */
  fill: (approvalId: string, username: string, password: string) =>
    request<{ status: ApprovalStatus }>(`/logins/approvals/${approvalId}`, { method: 'POST', body: { username, password } }),
  /** A página aberta pede login: manda o cartão para a conversa do bot. */
  ask: (botId: string, url: string) => request<{ site: string }>(`/logins/bots/${botId}/card`, { method: 'POST', body: { url } }),
  /** Preenche o cartão. Vazio, entra com o login do cofre. */
  enter: (cardId: string, data: { username: string; password: string } | { code: string } | Record<string, never>) =>
    request<{ status: ApprovalStatus }>(`/logins/cards/${cardId}`, { method: 'POST', body: data }),
  vault: () => request<SiteLogin[]>('/logins'),
  list: (botId: string) => request<SiteLogin[]>(`/logins/bots/${botId}`),
  remove: (id: string) => request<void>(`/logins/${id}`, { method: 'DELETE' }),
  /** Chave de uma ferramenta do catálogo. */
  appToken: (service: string, token: string) =>
    request<void>(`/plugins/apps/${service.replace('app:', '')}/token`, { method: 'POST', body: { token } }),
}
