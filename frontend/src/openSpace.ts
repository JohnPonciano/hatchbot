import type { User } from './api'

/** Espaço que esta aba está mostrando. Vai em cada pedido: se outra aba trocar, o servidor recusa. */
export const openSpace: { id: string | null; landing: { space: string; bot: string } | null } = {
  id: null,
  // Equipe recém-criada: ao abrir este espaço, a conversa começa neste bot.
  landing: null,
}

export function rememberSpace(user: User) {
  openSpace.id = user.space?.id ?? ''
  return user
}

export const landingBot = (user: User) => openSpace.landing && openSpace.landing.space === user.space?.id ? openSpace.landing.bot : null
