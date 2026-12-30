import { AtSign, Bot as BotIcon, Check, ChevronRight, Copy, Mail, MessageCircle, Pencil, X } from 'lucide-react'
import { useState } from 'react'
import { ApiError, errorMessage } from './api'
import { approvalsApi } from './approvalsApi'
import type { ApprovalDecision, ApprovalItem, ApprovalPage } from './approvalsApi'
import { loginUrl } from './pluginApps'
import { labelOf } from './readable'
import { Sends } from './Sends'
import { ToolArguments } from './ToolData'
import './approvals.css'

const channels = {
  whatsapp: { icon: MessageCircle, name: 'WhatsApp' }, instagram: { icon: AtSign, name: 'Instagram' },
  email: { icon: Mail, name: 'E-mail' }, app: { icon: BotIcon, name: 'ZaiZai' },
}

const runFormat = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'short' })

function waitingFor(value: string) {
  const minutes = Math.max(0, Math.round((Date.now() - Date.parse(value)) / 60_000))
  if (minutes < 1) return 'agora'
  if (minutes < 60) return `há ${minutes} min`
  return minutes < 60 * 24 ? `há ${Math.floor(minutes / 60)} h` : `há ${Math.floor(minutes / 1440)} d`
}

/** Fila única do que espera a pessoa: aprovar, editar ou recusar em um toque. */
export function ApprovalsView({ queue, focus, refresh, openBot, practise }: {
  queue: ApprovalPage | null; focus: string | null; refresh: () => Promise<void>; openBot: (id: string) => void
  practise?: () => Promise<void>
}) {
  // A primeira página vem do app, sempre atual. Aqui ficam as seguintes e o que acabou de ser decidido.
  const [more, setMore] = useState<ApprovalPage | null>(null)
  const [done, setDone] = useState<string[]>([])
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [practising, setPractising] = useState(false)

  async function run(work: () => Promise<void>) {
    setError('')
    try {
      await work()
    } catch (failure) {
      setError(errorMessage(failure))
    }
  }
  const loadMore = (cursor: string) => run(async () => {
    const page = await approvalsApi.list(cursor)
    setMore(current => ({ ...page, items: [...(current?.items ?? []), ...page.items] }))
  })
  function settled(item: ApprovalItem, text: string) {
    setDone(current => [...current, item.id])
    setNotice(text)
    void run(refresh)
  }

  const cursor = more ? more.next_cursor : queue?.next_cursor
  const all = queue && [...new Map([...queue.items, ...(more?.items ?? [])].map(item => [item.id, item])).values()]
  const items = all?.filter(item => !done.includes(item.id))
  const focused = focus && items?.some(item => item.id === focus) ? focus : null
  const sorted = items && [...items].sort((a, b) => Number(b.id === focused) - Number(a.id === focused))

  return <section className="list-page approvals-page">
    <h1>Aprovações</h1>
    <p className="page-intro">Tudo que seus bots prepararam e só fazem depois do seu OK.</p>
    {error && <p className="feedback" role="alert">{error}</p>}
    {notice && <p className="integration-success" role="status"><Check size={16} /> {notice}</p>}
    {focus && items && !focused && !notice && !cursor && <p className="muted" role="status">O pedido do aviso já foi decidido.</p>}
    {!sorted ? !error && <p className="loading" role="status">Carregando aprovações…</p>
      : sorted.length === 0 ? <div className="empty-state"><span className="empty-icon"><Check size={23} /></span>
        <h2>Nada esperando você</h2><p>A equipe está de olho. Quando algo precisar do seu OK, aparece aqui e no celular.</p>
        {practise && <button className="secondary" disabled={practising} onClick={() => {
          setPractising(true)
          setNotice('')
          void run(practise).finally(() => setPractising(false))
        }}>{practising ? 'Preparando…' : 'Treinar com um cliente de teste'}</button>}</div>
      : <ul className="approval-list">{sorted.map(item => <ApprovalCard key={item.id} item={item} focused={item.id === focused}
        openBot={openBot} onSettled={text => settled(item, text)} />)}</ul>}
    {cursor && <button className="secondary" onClick={() => void loadMore(cursor)}>Ver mais</button>}
    <Sends key={done.length} />
  </section>
}

/** Um pedido com o texto pronto e os botões. Também aparece em Hoje. */
export function ApprovalCard({ item, focused, onSettled, openBot }: {
  item: ApprovalItem; focused: boolean; onSettled: (text: string) => void; openBot: (id: string) => void
}) {
  const [text, setText] = useState(item.body)
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState<ApprovalDecision | null>(null)
  const [error, setError] = useState('')
  const alert = item.action === 'alert'
  const changed = editing && text.trim() !== item.body
  const { icon: Channel, name: channel } = channels[item.channel]
  const title = item.tool && item.server ? labelOf(item.tool, item.server) : item.title

  async function decide(decision: 'approve' | 'reject') {
    const sent: ApprovalDecision = decision === 'approve' && changed ? 'edit' : decision
    setBusy(sent)
    setError('')
    try {
      // Alerta: o bot não tem por onde enviar. O texto vai para a área de transferência.
      if (alert && decision === 'approve' && item.body) await navigator.clipboard.writeText(text.trim())
      const result = await approvalsApi.decide(item.id, sent, sent === 'edit' ? text.trim() : undefined)
      if (result.connect) {
        window.location.assign(await loginUrl(result.connect, item.id))
        return
      }
      onSettled(decision === 'reject' ? item.action === 'practice' ? 'Descartado. Você pode treinar de novo quando quiser.' : item.kind === 'routine' ? 'Recusado. Nada foi ligado.' : 'Recusado. Nada foi enviado.'
        : item.action === 'practice' ? `Primeira resposta aprovada. ${item.bot.name} guardou o exemplo, e nada foi enviado.`
        : alert ? (item.body ? 'Resposta copiada. Cole na conversa com o cliente.' : 'Marcado como resolvido.')
        : result.note ?? (item.kind === 'routine' ? 'Aprovado. Já está ligado.' : `Aprovado. ${item.bot.name} já vai fazer.`))
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 409) onSettled(failure.message)
      else setError(errorMessage(failure))
      setBusy(null)
    }
  }

  const approve = alert ? (item.body ? 'Copiar resposta' : 'Já resolvi') : item.kind === 'access' ? 'Conectar'
    : item.need === 'login' ? 'Já entrei' : item.need === 'confirm' ? 'Confirmar' : 'Aprovar'
  return <li className={`approval-item ${item.urgency} ${focused ? 'focused' : ''}`}>
    <header><Channel size={15} aria-label={channel} /><span>{item.bot.name}{item.space && ` · ${item.space}`}</span>
      <time dateTime={item.created_at} className={item.urgency === 'high' ? 'urgent' : ''}>{waitingFor(item.created_at)}</time></header>
    <h2>{item.customer ? `${item.customer}: ${title}` : title}</h2>
    {item.run_at && <p className="approval-why">{`Em ${runFormat.format(new Date(item.run_at))}`}</p>}
    {item.why && <p className="approval-why">{item.why}</p>}
    {item.arguments && Object.keys(item.arguments).length > 0 && <ToolArguments value={item.arguments} />}
    {editing ? <textarea autoFocus aria-label={`Texto de ${item.bot.name}`} rows={5} maxLength={item.action === 'browse_permission' ? 2000 : 8000} value={text} onChange={event => setText(event.target.value)} />
      : item.body && <p className="approval-body">{item.body}</p>}
    {item.need === 'permission' && <p className="approval-why">{item.single
      ? `Vale só para ${item.body ? 'este texto, enviado uma vez' : 'este passo'}.`
      : `Aprovar deixa ${item.bot.name} escrever, clicar e enviar neste site até terminar o pedido.`}</p>}
    {error && <p className="feedback" role="alert">{error}</p>}
    <div className="approval-actions">
      <button className="primary" disabled={!!busy || (editing && !text.trim())} onClick={() => void decide('approve')}>
        {alert && item.body ? <Copy size={17} /> : <Check size={17} />} {busy && busy !== 'reject' ? 'Um instante…' : changed && !alert ? 'Aprovar com a mudança' : approve}</button>
      {item.editable && !editing && <button className="secondary" disabled={!!busy} onClick={() => setEditing(true)}><Pencil size={16} /> Editar</button>}
      <button className="secondary" disabled={!!busy} onClick={() => void decide('reject')}><X size={17} /> {alert ? 'Descartar' : 'Recusar'}</button>
    </div>
    {item.bot.id && !item.space && <button className="text-button approval-open" onClick={() => openBot(item.bot.id!)}>
      {item.need === 'login' ? 'Abrir a conversa para entrar na conta' : 'Ver conversa'} <ChevronRight size={14} /></button>}
  </li>
}
