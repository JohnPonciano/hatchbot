import { request } from './api'

export type OrderState = 'paid' | 'pending' | 'cancelled' | 'expired'
export type PlanId = 'personal' | 'starter' | 'equipe'
interface PlanBase { label: string; monthly_credits: number; bots: number; users: number | null; machines: number; replies: number }
export interface PlanForSale extends PlanBase { id: PlanId; price_cents: number }
export interface PlanOrder { id: string; plan: PlanId; label: string; price_cents: number; created_at: string; state: OrderState; link: string }
export interface PlansView {
  current: PlanBase & { plan: string; for_sale: boolean }
  per_reply: number
  usage: { bots: number; users: number }
  plans: PlanForSale[]
  order: PlanOrder | null
}
export interface PlatformOrder {
  kind: 'plan' | 'pack'; id: string; item: string; label: string; price_cents: number; created_at: string; state: OrderState
  company_id: string; company: string; person: string | null; email: string | null
}
export interface PlatformOrders { orders: PlatformOrder[]; links: Record<string, string>; items: Record<string, string> }

export const orderStates: Record<OrderState, string> = {
  paid: 'Pago', pending: 'Aguardando pagamento', cancelled: 'Cancelado', expired: 'Expirado',
}

export const billingApi = {
  plans: () => request<PlansView>('/plans'),
  orderPlan: (plan: PlanId) => request<PlansView>('/plans/orders', { method: 'POST', body: { plan } }),
  cancelPlan: () => request<PlansView>('/plans/orders/cancel', { method: 'POST' }),
  cancelPack: (id: string) => request<void>(`/credits/packs/${id}/cancel`, { method: 'POST' }),
  orders: () => request<PlatformOrders>('/platform/orders'),
  confirmOrder: (order: PlatformOrder) => request<void>(`/platform/orders/${order.kind}/${order.id}/paid`, { method: 'POST' }),
  saveLinks: (links: Record<string, string>) => request<void>('/platform/orders/links', { method: 'PUT', body: { links } }),
}
