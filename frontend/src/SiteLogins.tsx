import { KeyRound, X } from 'lucide-react'
import { useState } from 'react'
import { errorMessage } from './api'
import type { Bot } from './api'
import { siteLogins } from './siteLogins'
import type { SiteLogin } from './siteLogins'

/** Logins que a pessoa guardou nos cartões do chat. Só o usuário aparece: a senha nunca volta para a tela. */
export function SiteLogins({ bot }: { bot: Bot }) {
  const [items, setItems] = useState<SiteLogin[]>([])
  const [error, setError] = useState('')
  // Abre já carregando, sem efeito.
  const [loader] = useState(() => (element: HTMLElement | null) => {
    if (element) siteLogins.list(bot.id).then(setItems).catch(failure => setError(errorMessage(failure)))
  })

  async function remove(item: SiteLogin) {
    if (!window.confirm(`Apagar o login de ${item.site}? ${bot.name} vai pedir de novo quando precisar.`)) return
    setError('')
    try {
      await siteLogins.remove(item.id)
      setItems(current => current.filter(other => other.id !== item.id))
    } catch (failure) {
      setError(errorMessage(failure))
    }
  }

  return <section className="settings-block" ref={loader}><h3>Logins guardados</h3>
    {items.length > 0 ? <ul className="settings-list">{items.map(item => <li key={item.id} className="site-login">
      <span className="settings-row-text"><strong>{item.site}</strong><small>{item.username}</small></span>
      <button type="button" className="icon-button" aria-label={`Apagar login de ${item.site}`} title="Apagar" onClick={() => void remove(item)}><X size={16} /></button>
    </li>)}</ul>
      : !error && <p className="settings-hint"><KeyRound size={14} aria-hidden="true" /> Nenhum ainda. Quando um site pedir senha, {bot.name} mostra um cartão seguro na conversa.</p>}
    {error && <p role="alert" className="form-error">{error}</p>}
  </section>
}
