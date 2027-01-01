import { request } from './api'

export type OrderState = 'paid' | 'pending' | 'cancelled' | 'expired'
export type PlanId = 'personal' | 'starter' | 'equipe'
/** O que foi combinado com uma empresa só. Sem número em `users`, não há limite de pessoas. */
export interface CustomTerms { label: string; price_cents: number; monthly_credits: number; bots: number; users: number | null; machines: number; own_key: boolean; notes: string }
interface PlanBase { label: string; monthly_credits: number; bots: number; users: number | null; machines: number; replies: number }
export interface PlanForSale extends PlanBase { id: PlanId; price_cents: number; own_key_cents: number }
export interface PlanOrder { id: string; plan: PlanId | 'custom'; own_key: boolean; label: string; price_cents: number; created_at: string; state: OrderState; link: string; pix: Pix | null }
/** O código para pagar e o QR code pronto para `<img>`. */
export interface Pix { code: string; qr: string }
export interface PlansView {
  current: PlanBase & { plan: string; own_key: boolean; for_sale: boolean; price_cents: number | null }
  offer: (CustomTerms & { replies: number }) | null
  renew: boolean
  per_reply: number
  usage: { bots: number; users: number }
  plans: PlanForSale[]
  enterprise: { price_cents: number; own_key_cents: number; monthly_credits: number; users: number; machines: number }
  extras: { label: string; price_cents: number }[]
  contact: string
  order: PlanOrder | null
  /** Pix automático ligado: o código aparece no pedido e o pagamento libera sozinho. */
  pix: boolean
  /** Plano pago nos últimos minutos. */
  paid: { id: string; label: string } | null
}
export interface PlatformOrder {
  kind: 'plan' | 'pack'; id: string; item: string; label: string; price_cents: number; created_at: string; state: OrderState
  company_id: string; company: string; person: string | null; email: string | null
}
export interface PlatformOrders { orders: PlatformOrder[]; links: Record<string, string>; items: Record<string, string>
  bank: { env: string; ok: boolean; error: string; checked_at: string } | null
  reviews: { txid: string; price_cents: number; note: string; checked_at: string; company_id: string; company: string }[]
}

export const orderStates: Record<OrderState, string> = {
  paid: 'Pago', pending: 'Aguardando pagamento', cancelled: 'Cancelado', expired: 'Expirado',
}

export const billingApi = {
  plans: () => request<PlansView>('/plans'),
  orderPlan: (plan: PlanId | 'custom', own_key: boolean) => request<PlansView>('/plans/orders', { method: 'POST', body: { plan, own_key } }),
  cancelPlan: () => request<PlansView>('/plans/orders/cancel', { method: 'POST' }),
  cancelPack: (id: string) => request<void>(`/credits/packs/${id}/cancel`, { method: 'POST' }),
  orders: () => request<PlatformOrders>('/platform/orders'),
  confirmOrder: (order: PlatformOrder) => request<void>(`/platform/orders/${order.kind}/${order.id}/paid`, { method: 'POST' }),
  resolvePix: (txid: string) => request<void>(`/platform/orders/pix/${txid}/resolved`, { method: 'POST' }),
  saveLinks: (links: Record<string, string>) => request<void>('/platform/orders/links', { method: 'PUT', body: { links } }),
}
