import type { User } from './api'

/** Espaço que esta aba está mostrando. Vai em cada pedido: se outra aba trocar, o servidor recusa. */
export const openSpace: { id: string | null } = { id: null }

export function rememberSpace(user: User) {
  openSpace.id = user.space?.id ?? ''
  return user
}
