import { useState } from 'react'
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

  async function decide(choice: 'once' | 'bot' | 'reject') {
    if (!approvalId) return
    setBusy(choice)
    try {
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
      <p className="mcp-warning"><ShieldCheck size={14} /> Só {payload.bot_name} recebe este acesso. Você pode tirar quando quiser nas configurações dele.</p>
      <div className="card-actions">
        <button className="primary small" disabled={!!busy} onClick={() => void decide('once')}><Check size={15} /> {busy === 'once' ? 'Conectando…' : 'Conectar e continuar'}</button>
        <button className="secondary small" disabled={!!busy} onClick={() => void decide('reject')}>{busy === 'reject' ? 'Recusando…' : 'Agora não'}</button>
      </div>
    </> : <Outcome approved={payload.status !== 'rejected'} text={payload.status === 'rejected' ? 'Não liberado' : 'Liberado'} />}
  </div>
}

const browseTitle = {
  permission: 'Posso continuar no navegador?',
  confirm: 'Confirme esta ação',
  login: 'Falta entrar na sua conta',
}

/** O navegador parou numa ação externa, numa ação sem volta ou num login. */
export function BrowsePermissionCard({ payload, onOpen, ...props }: CardProps<BrowsePermissionPayload> & { onOpen: () => void }) {
  const { busy, decide } = useDecision(props)
  const approve = { permission: 'Permitir nesta tarefa', confirm: 'Confirmar e continuar', login: 'Já entrei, continuar' }[payload.need]
  return <div className={`card approval-card ${payload.status}`}>
    <div className="card-heading"><Globe size={16} /><strong>{browseTitle[payload.need]}</strong>
      <span className="mcp-server">{payload.site}</span></div>
    <p className="card-summary">{payload.need === 'login'
      ? `Abra o navegador de ${payload.bot_name}, entre na conta e volte aqui.`
      : `Próximo passo: ${payload.step ?? payload.goal}`}</p>
    {payload.draft && <ToolResult text={payload.draft} failed={false} />}
    {payload.status === 'review' ? <>
      {payload.need === 'permission' && <p className="mcp-warning"><ShieldCheck size={14} /> {payload.bot_name} vai poder escrever, clicar e enviar até terminar este pedido. Botões de pagar ou apagar pedem outra confirmação.</p>}
      <div className="card-actions">
        {payload.need === 'login' && <button className="secondary small" onClick={onOpen}><Globe size={15} /> Abrir navegador</button>}
        <button className="primary small" disabled={!!busy} onClick={() => void decide('once')}><Check size={15} /> {busy === 'once' ? 'Continuando…' : approve}</button>
        {payload.need === 'permission' && <button className="secondary small" disabled={!!busy}
          title="Liga a autonomia deste bot: ele passa a enviar, alterar e publicar sem pedir, também com pagar e apagar. Você desliga nas configurações dele."
          onClick={() => { if (window.confirm(`Ligar a autonomia de ${payload.bot_name}? Ele passa a enviar, alterar, publicar, pagar e apagar sem pedir em nenhuma tarefa. Você pode desligar nas configurações dele.`)) void decide('bot') }}>{busy === 'bot' ? 'Ligando…' : 'Sempre permitir'}</button>}
        <button className="secondary small" disabled={!!busy} onClick={() => void decide('reject')}>{busy === 'reject' ? 'Parando…' : 'Parar'}</button>
      </div>
    </> : <Outcome approved={payload.status !== 'rejected'} text={payload.status === 'rejected' ? 'Recusado'
      : payload.scope === 'bot' ? 'Permitido sempre' : payload.need === 'login' ? 'Continuando' : 'Permitido nesta tarefa'} />}
  </div>
}
