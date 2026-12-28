import type { User } from './api'

export interface TrialNotice { text: string; urgent: boolean; action: string }

const DAY = 86400000
const date = new Intl.DateTimeFormat('pt-BR', { day: '2-digit', month: 'long' })

/** Dias que faltam do teste. Zero: acabou. */
export const trialDays = (end: string) => Math.max(0, Math.ceil((new Date(end).getTime() - Date.now()) / DAY))
export function trialLeft(end: string) {
  const days = trialDays(end)
  return days === 0 ? 'acabou' : days === 1 ? 'falta 1 dia' : `faltam ${days} dias`
}

/** A faixa do topo: a partir de 3 dias do fim do teste, pagamento atrasado ou modo leitura. */
export function trialNotice(user: User): TrialNotice | null {
  if (user.closed) return { text: 'Modo leitura: suas conversas continuam aqui, e os bots estão parados.', urgent: true, action: 'Reativar' }
  if (user.plan_status === 'past_due') return { text: 'O pagamento está atrasado. Regularize para os bots não pararem.', urgent: true, action: 'Ver pagamento' }
  if (user.plan_status !== 'trial' || !user.trial_ends_at) return null
  const end = new Date(user.trial_ends_at)
  const left = Math.ceil((end.getTime() - Date.now()) / DAY)
  if (left > 3) return null
  return {
    text: left <= 1 ? 'Seu teste acaba em menos de 24 horas.' : `Seu teste acaba em ${left} dias, em ${date.format(end)}.`,
    urgent: left <= 1, action: 'Continuar com o ZaiZai',
  }
}
