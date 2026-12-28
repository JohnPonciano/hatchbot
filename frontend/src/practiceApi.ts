import { request } from './api'

export const practiceApi = {
  /** Um cliente simulado pergunta e o rascunho do bot vai para Aprovações. Nada é enviado. */
  start: (botId?: string) => request<{ id: string }>('/practice', { method: 'POST', body: botId ? { bot_id: botId } : {} }),
}
