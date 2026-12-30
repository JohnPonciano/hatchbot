import { Check, ChevronRight, CircleCheck, InboxIcon, MessageCircle, Plug, RefreshCw, TriangleAlert } from 'lucide-react'
import { useState } from 'react'
import { errorMessage } from './api'
import type { User } from './api'
import { ApprovalCard } from './Approvals'
import type { ApprovalItem } from './approvalsApi'
import { SpaceCompany } from './SpaceCompany'
import { todayApi } from './todayApi'
import type { Connection, Today } from './todayApi'
import './today.css'

const timeFormat = new Intl.DateTimeFormat('pt-BR', { hour: '2-digit', minute: '2-digit' })
const dayFormat = new Intl.DateTimeFormat('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
const clock = (value: string) =>
  (new Date(value).toDateString() === new Date().toDateString() ? timeFormat : dayFormat).format(new Date(value))

const at = (value: string) => `${new Date(value).toDateString() === new Date().toDateString() ? 'às' : 'em'} ${clock(value)}`

const steps = {
  company: { title: 'Complete a ficha da empresa', text: 'Preços, horários e entrega: é o que o cliente mais pergunta.' },
  whatsapp: { title: 'Conecte o WhatsApp', text: 'Abra o navegador do bot, toque em WhatsApp e leia o QR code com o celular.' },
  approval: { title: 'Aprove a primeira resposta', text: 'Um cliente de teste pergunta, o bot escreve e você aprova. Nada é enviado.' },
}

const SHOWN = 3

/** O dia do espaço aberto em uma tela: quem espera, o que a equipe fez e se os apps seguem conectados. */
export function TodayView({ data, user, queue, openBot, whatsappBot, refresh, openApprovals, openCompany, openBrowser, hatch, practise }: {
  data: Today | null; user: User; queue: ApprovalItem[] | null; openBot: (botId: string) => void; whatsappBot: string | undefined; refresh: () => Promise<void>
  openApprovals: () => void; openCompany: () => void; openBrowser: (botId: string) => void; hatch: () => void; practise: () => Promise<void>
}) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [choosing, setChoosing] = useState(false)
  const [settled, setSettled] = useState<string[]>([])
  const [notice, setNotice] = useState('')

  async function run(key: string, work: () => Promise<void>) {
    setBusy(key)
    setError('')
    try {
      await work()
      await refresh()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy('')
    }
  }

  const act = (item: Connection, work: (item: Connection) => Promise<void>) => run(`${item.bot_id}${item.app}`, () => work(item))
  function connect() {
    if (!whatsappBot) return hatch()
    openBrowser(whatsappBot)
    void run('whatsapp', () => todayApi.follow(whatsappBot))
  }
  const missing = data?.checklist.filter(step => !step.done) ?? []
  const choose = !!data?.choose_company && user.space
  const open = { company: choose ? () => setChoosing(true) : openCompany, whatsapp: connect, approval: () => data?.pending_approvals ? openApprovals() : void run('practice', () => practise()) }
  // Conexão caída vem antes de tudo: enquanto isso, ninguém está sendo atendido.
  const broken = data?.connections.some(item => item.status !== 'connected' && item.status !== 'new')
  // O trabalho pronto, com o OK aqui mesmo. O que é de outro espaço fica na fila completa.
  const ready = (queue ?? []).filter(item => (user.space || !item.space) && !settled.includes(item.id))
  const approvals = (ready.length > 0 || notice) && <section className="today-ready" aria-label="Pronto para o seu OK">
    {ready.length > 0 && <h2 className="section-title">Pronto para o seu OK</h2>}
    {notice && <p className="integration-success" role="status"><Check size={16} /> {notice}</p>}
    <ul className="approval-list">{ready.slice(0, SHOWN).map(item => <ApprovalCard key={item.id} item={item} focused={false} openBot={openBot} onSettled={text => {
      setSettled(current => [...current, item.id])
      setNotice(text)
      void run('approvals', async () => {})
    }} />)}</ul>
    {ready.length > SHOWN && <button className="secondary" onClick={openApprovals}>Ver todos os pedidos <ChevronRight size={14} /></button>}
  </section>
  const checklist = data && missing.length > 0 && <>
    <h2 className="section-title">Para a equipe render mais</h2>
    <ul className="today-list">{data.checklist.map(step => {
      const pick = step.id === 'company' && choose
      const locked = step.id === 'company' && (choose ? !choose.can_manage : user.role !== 'admin')
      const { title, text } = pick ? { title: 'Escolha a empresa deste espaço', text: 'Até lá, os bots daqui não falam por nenhuma empresa.' } : steps[step.id]
      return <li key={step.id} className={step.done ? 'done' : ''}>
        <span className="today-mark">{step.done && <Check size={14} aria-label="Feito" />}</span>
        <div><strong>{title}</strong>{!step.done && <small>{locked ? `Peça a quem administra ${pick ? 'o espaço' : 'a empresa'}.` : text}</small>}</div>
        {!step.done && !locked && <button className="secondary small" disabled={busy === 'practice'} onClick={open[step.id]}>{busy === 'practice' && step.id === 'approval' ? 'Preparando…' : <>Abrir <ChevronRight size={14} /></>}</button>}
      </li>
    })}</ul>
  </>
  const connections = data && data.connections.length > 0 && <>
    <h2 className="section-title">Conexões</h2>
    <ul className="today-list">{data.connections.map(item => {
      const working = busy === `${item.bot_id}${item.app}` || item.asked
      return <li key={`${item.bot_id}${item.app}`} className={`connection ${item.status}`}>
        <span className="today-mark">{item.status === 'connected' ? <Plug size={14} /> : <TriangleAlert size={14} />}</span>
        <div><strong>{item.name} · {item.bot_name}</strong><small>{
          item.status === 'connected' ? `Conectado · conferido ${at(item.checked_at)}`
            : item.status === 'new' ? 'Ainda não conectado. No navegador do bot, toque em WhatsApp e leia o QR code.'
            : item.status === 'down' ? `Fora do ar desde ${clock(item.since)}. O navegador do bot não responde.`
              : `Desconectado desde ${clock(item.since)}. Entre de novo no navegador do bot.`
        }</small></div>
        <div className="today-actions">
          {(item.status === 'needs_login' || item.status === 'new') && <button className="primary small" onClick={() => openBrowser(item.bot_id)}>{item.status === 'new' ? 'Abrir navegador' : 'Reconectar'}</button>}
          <button className="secondary small" disabled={working} onClick={() => void act(item, todayApi.checkNow)}><RefreshCw size={14} /> {working ? 'Conferindo…' : 'Conferir agora'}</button>
          {item.status !== 'connected' && <button className="text-button today-forget" disabled={!!busy} onClick={() => void act(item, todayApi.forget)}>Parar de acompanhar</button>}
        </div>
      </li>
    })}</ul>
    <p className="muted today-note">O ZaiZai confere de hora em hora, das 8h às 20h, de segunda a sábado, e avisa se cair.</p>
  </>
  return <section className="list-page today-page">
    <h1>Hoje</h1>
    <p className="page-intro">O que espera você e o que a equipe já fez{user.space ? ` em ${user.space.name}` : ''}.</p>
    {error && <p className="feedback" role="alert">{error}</p>}
    {choosing && user.space && <SpaceCompany space={user.space} onDone={() => { setChoosing(false); void run('company', async () => {}) }} />}
    {!data ? <p className="loading" role="status">Carregando o dia…</p> : <>
      <div className="today-numbers">
        {data.waiting_conversations !== null && <div className={`today-card ${data.waiting_conversations ? 'attention' : ''}`}>
          <MessageCircle size={18} /><strong>{data.waiting_conversations}</strong>
          <span>{data.waiting_conversations === 1 ? 'conversa não lida' : 'conversas não lidas'} no WhatsApp</span>
          {data.waiting_checked_at && <small>Visto {at(data.waiting_checked_at)}</small>}</div>}
        <button className={`today-card ${data.pending_approvals ? 'attention' : ''}`} onClick={openApprovals}>
          <InboxIcon size={18} /><strong>{data.pending_approvals}</strong>
          <span>{data.pending_approvals === 1 ? 'pedido espera' : 'pedidos esperam'} o seu OK</span><small>Abrir aprovações</small></button>
        <div className="today-card"><CircleCheck size={18} /><strong>{data.drafts_approved}</strong>
          <span>{data.drafts_approved === 1 ? 'resposta aprovada' : 'respostas aprovadas'} hoje</span>
          {data.drafts_edited > 0 && <small>{data.drafts_edited} com a sua edição</small>}</div>
      </div>
      {broken ? <>{connections}{approvals}{checklist}</> : <>{approvals}{checklist}{connections}</>}
    </>}
  </section>
}
