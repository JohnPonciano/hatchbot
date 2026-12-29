import { CircleAlert, Check, Clock3 } from 'lucide-react'
import { useState } from 'react'
import { errorMessage } from './api'
import { approvalsApi } from './approvalsApi'
import type { Send } from './approvalsApi'

const states: Record<Send['status'], string> = {
  queued: 'Na fila', sending: 'Enviando', sent: 'Enviada', unconfirmed: 'Enviada, sem confirmação de entrega',
  uncertain: 'Não deu para confirmar', failed: 'Não enviada',
}
const when = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'short', timeZone: 'America/Sao_Paulo' })
const open = (item: Send) => item.status === 'queued' || item.status === 'sending'

/** O que saiu para clientes: quem aprovou, o texto, para quem, quando e no que deu. */
export function Sends() {
  const [items, setItems] = useState<Send[]>([])
  const [cursor, setCursor] = useState<string | null>(null)
  const [error, setError] = useState('')
  // Abre já carregando, sem efeito, e acompanha enquanto houver envio em andamento.
  const [loader] = useState(() => (element: HTMLElement | null) => {
    async function load() {
      try {
        const page = await approvalsApi.sends()
        if (!element?.isConnected) return
        setItems(page.items)
        setCursor(page.next_cursor)
        if (page.items.some(open)) window.setTimeout(() => void load(), 3000)
      } catch (failure) {
        setError(errorMessage(failure))
      }
    }
    if (element) void load()
  })

  async function more(next: string) {
    try {
      const page = await approvalsApi.sends(next)
      setItems(current => [...current, ...page.items])
      setCursor(page.next_cursor)
    } catch (failure) {
      setError(errorMessage(failure))
    }
  }

  return <section ref={loader} aria-label="Mensagens enviadas" className="sends">
    {error && <p className="feedback" role="alert">{error}</p>}
    {items.length > 0 && <>
      <h2 className="section-title">Mensagens a clientes</h2>
      <ul>{items.map(item => <li key={item.id} className={item.status}>
        <details>
          <summary>
            {open(item) ? <Clock3 size={16} /> : item.status === 'sent' || item.status === 'unconfirmed' ? <Check size={16} /> : <CircleAlert size={16} />}
            <span><strong>{item.recipient}</strong><small>{states[item.status]} · {when.format(new Date(item.updated_at))}</small></span>
          </summary>
          <p className="approval-body">{item.body}</p>
          {item.reason && <p className="approval-why">{item.reason}</p>}
          <p className="approval-why">{item.bot_name}{item.space && ` · ${item.space}`} · {item.approved_by ? `aprovada por ${item.approved_by}` : 'enviada pela autonomia do bot'} em {when.format(new Date(item.created_at))}</p>
        </details>
      </li>)}</ul>
      {cursor && <button className="secondary" onClick={() => void more(cursor)}>Ver mais envios</button>}
    </>}
  </section>
}
