import { useState } from 'react'
import { SecretForm } from './SecretForm'
import { siteLogins } from './siteLogins'
import { LoginCard, LoginHead } from './LoginCard'
import { Check, Globe, Plug, ShieldCheck, X } from 'lucide-react'
import { ToolResult } from './ToolData'
import { api } from './api'
import { loginUrl } from './pluginApps'
import type { AccessPayload, BrowsePermissionPayload } from './api'

type CardProps<T> = {
  payload: T; approvalId?: string | null; onChanged: () => void; report: (error: unknown) => void
}

function useDecision({ approvalId, onChanged, report }: Omit<CardProps<unknown>, 'payload'>) {
  const [busy, setBusy] = useState<'once' | 'bot' | 'reject' | null>(null)

  async function decide(choice: 'once' | 'bot' | 'reject', before?: () => Promise<unknown>) {
    if (!approvalId) return
    setBusy(choice)
    try {
      await before?.()
      const result = await api.decide(approvalId, choice === 'reject' ? 'reject' : 'approve', undefined, choice === 'bot' ? 'bot' : 'once')
      if (result.connect) {
        // Falta o login: vai ao serviço e, na volta, a tarefa deste cartão continua.
        const url = await loginUrl(result.connect, approvalId)
        window.location.assign(url)
        return
      }
      onChanged()
    } catch (error) {
      report(error)
    }
    setBusy(null)
  }

  return { busy, decide }
}

function Outcome({ approved, text }: { approved: boolean; text: string }) {
  return <p className={`decision ${approved ? 'approved' : 'rejected'}`} role="status">
    {approved ? <Check size={14} /> : <X size={14} />} {text}
  </p>
}

/** O bot precisa de um serviço: um toque conecta ou libera, e ele continua o pedido. */
export function AccessCard({ payload, ...props }: CardProps<AccessPayload>) {
  const { busy, decide } = useDecision(props)
  return <div className={`card approval-card ${payload.status}`}>
    <div className="card-heading"><Plug size={16} /><strong>{payload.bot_name} precisa do {payload.service_name}</strong></div>
    {payload.why && <p className="card-summary">{payload.why}</p>}
    {payload.status === 'review' ? <>
      {payload.token_help ? <SecretForm secret={`Chave do ${payload.service_name}`} action="Conectar e continuar" busy={busy === 'once'}
        note={`${payload.token_help} A chave fica criptografada e não aparece no chat.`}
        onSubmit={token => void decide('once', () => siteLogins.appToken(payload.service, token.trim()))}>
        <button type="button" className="secondary small" disabled={!!busy} onClick={() => void decide('reject')}>{busy === 'reject' ? 'Recusando…' : 'Agora não'}</button>
      </SecretForm> : <><p className="mcp-warning"><ShieldCheck size={14} /> Só {payload.bot_name} recebe este acesso. Você pode tirar quando quiser nas configurações dele.</p>
      <div className="card-actions">
        <button className="primary small" disabled={!!busy} onClick={() => void decide('once')}><Check size={15} /> {busy === 'once' ? 'Conectando…' : 'Conectar e continuar'}</button>
        <button className="secondary small" disabled={!!busy} onClick={() => void decide('reject')}>{busy === 'reject' ? 'Recusando…' : 'Agora não'}</button>
      </div></>}
    </> : <Outcome approved={payload.status !== 'rejected'} text={payload.status === 'rejected' ? 'Não liberado' : 'Liberado'} />}
  </div>
}

const browseTitle = {
  permission: 'Posso continuar no navegador?',
  confirm: 'Confirme esta ação',
  login: 'Falta entrar na sua conta',
}

/** O navegador parou numa ação externa, numa ação sem volta ou num login. */
export function BrowsePermissionCard(props: CardProps<BrowsePermissionPayload> & { onOpen: () => void }) {
  return props.payload.manual ? <LoginCard {...props} /> : <TaskPermissionCard {...props} />
}

function TaskPermissionCard({ payload, onOpen, ...props }: CardProps<BrowsePermissionPayload> & { onOpen: () => void }) {
  const { busy, decide } = useDecision(props)
  const [byHand, setByHand] = useState(false)
  const [sending, setSending] = useState(false)
  const form = payload.need === 'login' && !!payload.form && !byHand

  async function fill(password: string, username: string) {
    if (!props.approvalId) return
    setSending(true)
    try {
      await siteLogins.fill(props.approvalId, username, password)
      props.onChanged()
    } catch (error) {
      props.report(error)
    }
    setSending(false)
  }

  const approve = { permission: !payload.single ? 'Permitir nesta tarefa' : payload.draft ? 'Aprovar este texto' : 'Permitir só este passo', confirm: 'Confirmar e continuar', login: 'Já entrei, continuar' }[payload.need]
  if (form && payload.status === 'review') return <div className="card approval-card site-login-card review">
    <LoginHead title="Entrar na conta" site={payload.site} />
    <SecretForm withUser secret="Senha" action="Entrar e continuar" working="Entrando…" busy={sending}
      problem={payload.retry && !sending ? 'O site não aceitou o login guardado. Confira e tente de novo.' : ''}
      note="Vai criptografado para o cofre. A IA não vê." onSubmit={(password, username) => void fill(password, username)}>
      <button type="button" className="text-button" disabled={sending || !!busy} onClick={() => setByHand(true)}><Globe size={15} /> Entrar pelo navegador</button>
      <button type="button" className="text-button" disabled={sending || !!busy} onClick={() => void decide('reject')}>{busy === 'reject' ? 'Parando…' : 'Parar'}</button>
    </SecretForm>
  </div>
  return <div className={`card approval-card ${payload.status}`}>
    <div className="card-heading"><Globe size={16} /><strong>{browseTitle[payload.need]}</strong>
      <span className="mcp-server">{payload.site}</span></div>
    <p className="card-summary">{ payload.need === 'login' ? payload.status !== 'review' ? 'Para continuar, precisei entrar neste site.' : `Abra o navegador de ${payload.bot_name}, entre na conta e volte aqui.`
      : `Próximo passo: ${payload.step ?? payload.goal}`}</p>
    {payload.draft && <ToolResult text={payload.draft} failed={false} />}
    {payload.status === 'review' ? <>
      {payload.need === 'permission' && <p className="mcp-warning"><ShieldCheck size={14} /> {payload.single
        ? payload.draft ? 'Vale só para este texto, enviado uma vez. Outro texto pede outra aprovação.' : 'Vale só para este passo. O próximo pede outra aprovação.'
        : `${payload.bot_name} vai poder escrever, clicar e enviar até terminar este pedido. Botões de pagar ou apagar pedem outra confirmação.`}</p>}
      <div className="card-actions">
        {payload.need === 'login' && <button className="secondary small" onClick={onOpen}><Globe size={15} /> Abrir navegador</button>}
        <button className="primary small" disabled={!!busy} onClick={() => void decide('once')}><Check size={15} /> {busy === 'once' ? 'Continuando…' : approve}</button>
        {payload.need === 'permission' && <button className="secondary small" disabled={!!busy}
          title={`Muda ${payload.bot_name} para “Faz e me avisa”. Pagar e apagar continuam pedindo confirmação.`}
          onClick={() => { if (window.confirm(`Deixar ${payload.bot_name} enviar e alterar sem perguntar em todas as tarefas? Ele conta no chat o que fez, e pagar ou apagar continua pedindo sua confirmação. Você pode mudar nas configurações dele.`)) void decide('bot') }}>{busy === 'bot' ? 'Ligando…' : 'Sempre permitir'}</button>}
        <button className="secondary small" disabled={!!busy} onClick={() => void decide('reject')}>{busy === 'reject' ? 'Parando…' : 'Parar'}</button>
      </div>
    </> : <Outcome approved={payload.status !== 'rejected'} text={payload.status === 'rejected' ? 'Recusado'
      : payload.scope === 'bot' ? 'Permitido sempre' : payload.need === 'login' ? 'Continuando' : payload.single ? 'Aprovado' : 'Permitido nesta tarefa'} />}
  </div>
}
