import { KeyRound, LockKeyhole, X } from 'lucide-react'
import { useState } from 'react'
import { errorMessage } from './api'
import type { Bot } from './api'
import { siteLogins } from './siteLogins'
import type { SiteLogin } from './siteLogins'
import './browserType.css'

/** Lista do cofre. Só o usuário aparece: a senha nunca volta para a tela. */
function useVault(fetch: () => Promise<SiteLogin[]>) {
  const [items, setItems] = useState<SiteLogin[]>([])
  const [error, setError] = useState('')
  // Abre já carregando, sem efeito.
  const [loader] = useState(() => (element: HTMLElement | null) => {
    if (element) fetch().then(setItems).catch(failure => setError(errorMessage(failure)))
  })

  async function remove(item: SiteLogin) {
    if (!window.confirm(`Apagar o login de ${item.site}? ${item.bot ?? 'O bot'} vai pedir de novo quando precisar.`)) return
    setError('')
    try {
      await siteLogins.remove(item.id)
      setItems(current => current.filter(other => other.id !== item.id))
    } catch (failure) {
      setError(errorMessage(failure))
    }
  }

  return { loader, error, list: items.length > 0 && <ul className="settings-list">{items.map(item => <li key={item.id} className="site-login">
    <span className="settings-row-text"><strong>{item.site}</strong><small>{item.username}{item.bot && ` · ${item.bot}`}</small></span>
    <button type="button" className="icon-button" aria-label={`Apagar login de ${item.site}`} title="Apagar" onClick={() => void remove(item)}><X size={16} /></button>
  </li>)}</ul> }
}

/** O que está no cofre para um bot, nas configurações dele. */
export function SiteLogins({ bot }: { bot: Bot }) {
  const { loader, list, error } = useVault(() => siteLogins.list(bot.id))
  return <section className="settings-block" ref={loader}><h3>Cofre de logins</h3>
    {list || !error && <p className="settings-hint"><KeyRound size={14} aria-hidden="true" /> Nenhum ainda. Quando um site pedir senha, {bot.name} mostra uma caixa segura para você entrar.</p>}
    {error && <p role="alert" className="form-error">{error}</p>}
  </section>
}

/** O cofre inteiro da pessoa, no Perfil. */
export function VaultPanel() {
  const { loader, list, error } = useVault(siteLogins.vault)
  return <section className="bot-editor vault-panel" ref={loader}>
    <h2><LockKeyhole size={18} /> Cofre de logins</h2>
    <p className="muted">Logins de sites que os seus bots usam. Ficam criptografados, e cada um vale só para um bot e um site. A senha não aparece aqui, no chat nem para a IA.</p>
    {list || !error && <p className="muted">Nenhum ainda. Abra um site no navegador de um bot e entre pela caixa de login: ele fica guardado aqui.</p>}
    {error && <p role="alert" className="form-error">{error}</p>}
  </section>
}
