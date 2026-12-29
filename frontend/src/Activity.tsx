import { Download } from 'lucide-react'
import { useState } from 'react'
import { errorMessage, request } from './api'

interface BotDay { bot_id: string | null; name: string; replies: number; tasks: number; credits: number; sent: number; failed: number }
interface Summary {
  bots: BotDay[]; credits: number; replies: number; tasks: number; sent: number; failed: number
  pending: number; decided: number; wait_seconds: number | null; whole_company: boolean
}

const number = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1 })
const iso = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Sao_Paulo' })
const periods = { today: 'Hoje', yesterday: 'Ontem', week: '7 dias' }
type Period = keyof typeof periods

const count = (value: number, one: string, many: string) => `${number.format(value)} ${value === 1 ? one : many}`

function range(period: Period) {
  const ago = (days: number) => iso.format(new Date(Date.now() - days * 86_400_000))
  if (period === 'yesterday') return `start=${ago(1)}&end=${ago(1)}`
  return `start=${ago(period === 'week' ? 6 : 0)}&end=${ago(0)}`
}

function wait(seconds: number) {
  if (seconds < 90) return `${Math.max(1, Math.round(seconds))} s`
  return seconds < 5400 ? `${Math.round(seconds / 60)} min` : `${number.format(seconds / 3600)} h`
}

/** O que os bots fizeram no período e quanto custou, do mesmo extrato que a franquia usa. */
export function Activity() {
  const [period, setPeriod] = useState<Period>('today')
  const [data, setData] = useState<Summary | null>(null)
  const [error, setError] = useState('')
  async function load(next: Period) {
    setPeriod(next)
    setError('')
    try {
      setData(await request<Summary>(`/activity?${range(next)}`))
    } catch (failure) {
      setError(errorMessage(failure))
    }
  }
  const [start] = useState(() => (element: HTMLElement | null) => { if (element) void load('today') })

  return <section ref={start} className="usage-panel activity" aria-label="O que os bots fizeram">
    <header><h2>O que os bots fizeram</h2>
      <div role="group" aria-label="Período">{(Object.keys(periods) as Period[]).map(item =>
        <button key={item} type="button" className="secondary" aria-pressed={period === item} onClick={() => void load(item)}>{periods[item]}</button>)}</div></header>
    {error && <p className="feedback" role="alert">{error}</p>}
    {data && <>
      <p className="activity-total"><strong>{count(data.credits, 'crédito', 'créditos')}</strong> · {count(data.replies, 'resposta', 'respostas')}
        {data.tasks > 0 && ` · ${count(data.tasks, 'tarefa no navegador', 'tarefas no navegador')}`}
        {data.sent > 0 && ` · ${count(data.sent, 'mensagem enviada', 'mensagens enviadas')}`}
        {data.failed > 0 && ` · ${count(data.failed, 'envio com falha', 'envios com falha')}`}</p>
      {data.bots.length > 0 && <div className="usage-table"><table>
        <thead><tr><th>Bot</th><th>Créditos</th><th>Respostas</th><th>Navegador</th><th>Enviadas</th><th>Falhas</th></tr></thead>
        <tbody>{data.bots.map(bot => <tr key={bot.bot_id ?? bot.name}><td><strong>{bot.name}</strong></td><td>{number.format(bot.credits)}</td><td>{bot.replies}</td><td>{bot.tasks}</td>
          <td>{bot.sent}</td><td className={bot.failed ? 'bad' : ''}>{bot.failed}</td></tr>)}</tbody></table></div>}
      <p className="template-help">{data.pending > 0 ? `${count(data.pending, 'pedido espera', 'pedidos esperam')} aprovação. ` : 'Nada esperando aprovação. '}
        {data.decided > 0 && data.wait_seconds !== null && `${count(data.decided, 'decidido', 'decididos')} no período, em geral ${wait(data.wait_seconds)} depois do pedido.`}</p>
      <p className="template-help">{data.whole_company ? 'Conta a empresa inteira.' : 'Conta só o que é seu ou deste espaço.'} <a href={`/api/activity/log.csv?${range(period)}`} download><Download size={13} /> Baixar o registro</a></p>
    </>}
  </section>
}
