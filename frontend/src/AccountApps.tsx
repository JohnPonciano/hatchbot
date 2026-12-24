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
/** Só para quem vende produtos, ou para quem busca pelo nome. */
const shops: typeof apps = [
  { id: 'nuvemshop', name: 'Nuvemshop', detail: 'Consulta pedidos e produtos da sua loja. Você entra uma vez no navegador do bot.' },
  { id: 'mercadolivre', name: 'Mercado Livre', detail: 'Consulta vendas e perguntas da sua conta. Você entra uma vez no navegador do bot.' },
]
const logos = new Set(['whatsapp', 'instagram'])
export const accountMatch = (search: string) => [...apps, ...shops].some(app => app.name.toLowerCase().includes(search))

export function AccountApps({ bots, search, fit, browse }: { bots: Bot[]; search: string; fit: string[]; browse: (target: { id: string; app: string }) => void }) {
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

  const groups = [
    { title: 'Conversas com clientes', shown: apps },
    { title: 'Sua loja online', shown: search ? shops : shops.filter(app => fit.includes(app.id)) },
  ].map(group => ({ ...group, shown: group.shown.filter(app => app.name.toLowerCase().includes(search)) })).filter(group => group.shown.length)
  if (!groups.length) return null
  return <div className="account-apps" ref={loader}>
    {groups.map(group => <section key={group.title} className="tool-group"><h2>{group.title}</h2><ul className="tool-grid">{group.shown.map(app => {
      const users = linked(app.id)
      return <li key={app.id}><button type="button" className="tool-card" aria-label={`Conectar ${app.name}`} onClick={() => setPicking(app)}>
        {logos.has(app.id) ? <span className="tool-logo"><img src={`/icons/plugins/${app.id}.svg`} alt="" width={24} height={24} /></span>
          : <span className="tool-logo letter" style={{ background: '#1d4ed8' }} aria-hidden="true">{app.name[0]}</span>}
        <span className="tool-card-text"><strong>{app.name}</strong><span>{app.detail}</span>
          {users.length > 0 && <span className="tool-state ok"><CircleCheck size={14} /> {users.map(bot => bot.name).join(', ')}</span>}</span>
        {!users.length && <span className="tool-card-action">Conectar</span>}
      </button></li>
    })}</ul></section>)}
    {picking && <Modal label={`Qual bot vai usar: ${picking.name}?`} onClose={() => setPicking(null)}>
      <header><h2>Qual bot vai usar: {picking.name}?</h2></header>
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
  </div>
}
