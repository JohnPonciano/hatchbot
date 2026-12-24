import { CircleCheck } from 'lucide-react'
import { useState } from 'react'
import { request } from './api'
import type { Bot } from './api'
import { Creature } from './Egg'
import { Modal } from './Spaces'
import { todayApi } from './todayApi'
import type { Connection } from './todayApi'
import { WhatsAppPrep } from './WhatsAppPrep'

/** Contas que o bot usa pelo navegador dele: não têm login por aplicativo, a pessoa entra uma vez. */
const apps = [
  { id: 'whatsapp', name: 'WhatsApp', detail: 'Lê as conversas e prepara as respostas. Você conecta pelo QR code.' },
  { id: 'instagram', name: 'Instagram', detail: 'Lê as mensagens e comentários da conta em que você entrar.' },
]
export const accountMatch = (search: string) => apps.some(app => app.name.toLowerCase().includes(search))

export function AccountApps({ bots, search, browse }: { bots: Bot[]; search: string; browse: (target: { id: string; app: string }) => void }) {
  const [links, setLinks] = useState<Connection[]>([])
  const [picking, setPicking] = useState<typeof apps[number] | null>(null)
  const [preparing, setPreparing] = useState<Bot | null>(null)
  // Abre já carregando, sem efeito. Sem o estado, o cartão ainda serve para conectar.
  const [loader] = useState(() => (element: HTMLElement | null) => {
    if (element) request<Connection[]>('/connections/health').then(setLinks).catch(() => undefined)
  })
  const linked = (app: string) => bots.filter(bot => links.some(link => link.app === app && link.bot_id === bot.id && link.status === 'connected'))

  function choose(app: string, bot: Bot) {
    setPicking(null)
    if (app === 'whatsapp' && !linked(app).includes(bot)) setPreparing(bot)
    else browse({ id: bot.id, app })
  }

  const shown = apps.filter(app => app.name.toLowerCase().includes(search))
  if (!shown.length) return null
  return <section className="tool-group" ref={loader}><h2>Conversas com clientes</h2>
    <ul className="tool-grid">{shown.map(app => {
      const users = linked(app.id)
      return <li key={app.id}><button type="button" className="tool-card" aria-label={`Conectar ${app.name}`} onClick={() => setPicking(app)}>
        <span className="tool-logo"><img src={`/icons/plugins/${app.id}.svg`} alt="" width={24} height={24} /></span>
        <span className="tool-card-text"><strong>{app.name}</strong><span>{app.detail}</span>
          {users.length > 0 && <span className="tool-state ok"><CircleCheck size={14} /> {users.map(bot => bot.name).join(', ')}</span>}</span>
        {!users.length && <span className="tool-card-action">Conectar</span>}
      </button></li>
    })}</ul>
    {picking && <Modal label={`Qual bot vai usar o ${picking.name}?`} onClose={() => setPicking(null)}>
      <header><h2>Qual bot vai usar o {picking.name}?</h2></header>
      {bots.length === 0 ? <p>Você ainda não tem bots aqui. Crie um pelo + da lateral e volte.</p>
        : <ul className="tool-bots">{bots.map(bot => <li key={bot.id}><button type="button" className="account-bot" onClick={() => choose(picking.id, bot)}>
          <Creature shape={bot.shape} color={bot.color} size={28} /> <span>{bot.name}</span>
          {linked(picking.id).includes(bot) && <small>Conectado</small>}
        </button></li>)}</ul>}
    </Modal>}
    {preparing && <WhatsAppPrep name={preparing.name} onClose={() => setPreparing(null)} onOpen={() => {
      setPreparing(null)
      browse({ id: preparing.id, app: 'whatsapp' })
      void todayApi.follow(preparing.id).catch(() => undefined)
    }} />}
  </section>
}
