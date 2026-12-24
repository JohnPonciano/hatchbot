import { request } from './api'
import type { ApprovalStatus } from './api'

export interface SiteLogin { id: string; site: string; username: string }

export const siteLogins = {
  /** Guarda o login no cofre e continua a tarefa que pediu. A senha não volta em nenhuma resposta. */
  fill: (approvalId: string, username: string, password: string) =>
    request<{ status: ApprovalStatus }>(`/logins/approvals/${approvalId}`, { method: 'POST', body: { username, password } }),
  list: (botId: string) => request<SiteLogin[]>(`/logins/bots/${botId}`),
  remove: (id: string) => request<void>(`/logins/${id}`, { method: 'DELETE' }),
  /** Chave de uma ferramenta do catálogo. */
  appToken: (service: string, token: string) =>
    request<void>(`/plugins/apps/${service.replace('app:', '')}/token`, { method: 'POST', body: { token } }),
}
