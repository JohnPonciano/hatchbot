import { BellRing, CalendarClock, Check, FlaskConical, Plus, X } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { agendaApi } from './agendaApi'
import type { AgendaInfo, AgendaRules, AgendaService, FreeDay, Place } from './agendaApi'
import { errorMessage } from './api'
import './agenda.css'

const weekdays = ['Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado', 'Domingo']
const places: Record<Place, string> = { presencial: 'Presencial', online: 'Online (Google Meet)', cliente: 'No endereço do cliente' }
const zones = [
  ['America/Sao_Paulo', 'Brasília'], ['America/Manaus', 'Manaus e Cuiabá'], ['America/Rio_Branco', 'Acre'], ['America/Noronha', 'Noronha'],
]
const dayLabel = (day: FreeDay) => `${day.dia}, ${day.data.slice(8)}/${day.data.slice(5, 7)}`

type Change = (changes: Partial<AgendaRules>) => void

function Services({ rules, change }: { rules: AgendaRules; change: Change }) {
  const edit = (index: number, changes: Partial<AgendaService>) =>
    change({ services: rules.services.map((item, position) => position === index ? { ...item, ...changes } : item) })
  return <fieldset className="agenda-block"><legend>Serviços</legend>
    {rules.services.map((item, index) => <div key={index} className="agenda-service">
      <input aria-label={`Nome do serviço ${index + 1}`} placeholder="Ex.: Avaliação" maxLength={80} required value={item.name}
        onChange={event => edit(index, { name: event.target.value })} />
      <label className="agenda-unit"><input type="number" aria-label={`Duração do serviço ${index + 1}`} min={5} max={600} required value={item.minutes || ''}
        onChange={event => edit(index, { minutes: event.target.valueAsNumber || 0 })} /> min</label>
      <select aria-label={`Onde é o serviço ${index + 1}`} value={item.place} onChange={event => edit(index, { place: event.target.value as Place })}>
        {Object.entries(places).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select>
      <button type="button" className="icon-button" aria-label={`Tirar ${item.name || 'serviço'}`} disabled={rules.services.length === 1}
        onClick={() => change({ services: rules.services.filter((_, position) => position !== index) })}><X size={16} /></button>
    </div>)}
    {rules.services.length < 20 && <button type="button" className="text-button" onClick={() =>
      change({ services: [...rules.services, { name: '', minutes: 60, place: 'presencial' }] })}><Plus size={15} /> Outro serviço</button>}
  </fieldset>
}

function Hours({ rules, change }: { rules: AgendaRules; change: Change }) {
  return <fieldset className="agenda-block"><legend>Dias e horários</legend>
    {weekdays.map((label, day) => {
      const own = rules.windows.filter(item => item.day === day)
      const set = (periods: { start: string; end: string }[]) => change({
        windows: [...rules.windows.filter(item => item.day !== day), ...periods.map(item => ({ day, start: item.start, end: item.end }))],
      })
      return <div key={label} className="agenda-day">
        <label className="agenda-open"><input type="checkbox" checked={own.length > 0}
          onChange={event => set(event.target.checked ? [{ start: '09:00', end: '18:00' }] : [])} /> {label}</label>
        {own.length === 0 ? <span className="muted">Fechado</span> : <div className="agenda-periods">
          {own.map((item, index) => {
            const edit = (changes: { start?: string; end?: string }) => set(own.map((each, position) => position === index ? { ...each, ...changes } : each))
            return <span key={index} className="agenda-period">
              <input type="time" required aria-label={`${label}, início ${index + 1}`} value={item.start} onChange={event => edit({ start: event.target.value })} />
              até <input type="time" required aria-label={`${label}, fim ${index + 1}`} value={item.end} onChange={event => edit({ end: event.target.value })} />
              {index > 0 && <button type="button" className="icon-button" aria-label={`Tirar o período ${index + 1} de ${label}`}
                onClick={() => set(own.filter((_, position) => position !== index))}><X size={14} /></button>}
            </span>
          })}
          {own.length === 1 && <button type="button" className="text-button" onClick={() =>
            set([{ start: own[0].start, end: '12:00' }, { start: '13:00', end: own[0].end }])}>Pôr pausa</button>}
        </div>}
      </div>
    })}
  </fieldset>
}

/** O que o bot ofereceria e o que aconteceria ao marcar, com as regras da tela, mesmo sem salvar. */
function Simulation({ rules, connected }: { rules: AgendaRules; connected: boolean }) {
  const [service, setService] = useState('')
  const [client, setClient] = useState('')
  const [email, setEmail] = useState('')
  const [days, setDays] = useState<FreeDay[] | null>(null)
  const [result, setResult] = useState<{ notice: string; message: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const chosen = rules.services.some(item => item.name === service) ? service : rules.services[0].name
  const asked = { rules, service: chosen, client, email }

  async function run(work: () => Promise<void>) {
    setBusy(true)
    setError('')
    setResult(null)
    try {
      await work()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  return <section className="agenda-block agenda-simulation" aria-label="Simular uma marcação">
    <h3><FlaskConical size={16} /> Simular uma marcação</h3>
    <p className="muted">{connected ? 'Usa os compromissos da sua Agenda Google.' : 'Sem a Agenda Google, considera só as regras acima.'} Nada é marcado nem enviado.</p>
    <div className="agenda-service agenda-test">
      <select aria-label="Serviço da simulação" value={chosen} onChange={event => { setService(event.target.value); setDays(null); setResult(null) }}>
        {rules.services.map((item, index) => <option key={index}>{item.name}</option>)}</select>
      <input aria-label="Cliente da simulação" placeholder="Nome do cliente" maxLength={80} value={client} onChange={event => { setClient(event.target.value); setResult(null) }} />
      <input type="email" aria-label="E-mail da simulação" placeholder="E-mail, se quiser convite" maxLength={254} value={email} onChange={event => { setEmail(event.target.value); setResult(null) }} />
      <button type="button" className="secondary" disabled={busy || !chosen.trim()} onClick={() => void run(async () => setDays((await agendaApi.hours(asked)).days))}>
        {busy && !days ? 'Vendo…' : 'Ver horários livres'}</button>
    </div>
    {error && <p className="feedback" role="alert">{error}</p>}
    {days && (days.length === 0 ? <p className="muted" role="status">Nenhum horário livre nas próximas duas semanas.</p>
      : <div className="agenda-days">{days.slice(0, 6).map(day => <div key={day.data}><strong>{dayLabel(day)}</strong>
        <div>{day.livres.map(hour => <button key={hour} type="button" className="secondary small" disabled={busy}
          onClick={() => void run(async () => setResult(await agendaApi.rehearse(asked, `${day.data}T${hour}`)))}>{hour}</button>)}</div></div>)}</div>)}
    {result && <div className="agenda-result" role="status">
      <p><strong>O que você aprovaria</strong>{result.notice}</p>
      <p><strong>Exemplo de confirmação para o cliente</strong>{result.message}</p>
      <small>Simulação: nada foi marcado nem enviado.</small>
    </div>}
  </section>
}

function Reminder({ info, onOn }: { info: AgendaInfo; onOn: () => void }) {
  const [bot, setBot] = useState(info.bots[0]?.id ?? '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function start() {
    setBusy(true)
    setError('')
    try {
      await agendaApi.remind(bot, info.reminder.goal, info.reminder.at)
      onOn()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  return <section className="agenda-block" aria-label="Lembrete na véspera">
    <h3><BellRing size={16} /> Lembrete na véspera</h3>
    <p className="muted">Todo dia às {info.reminder.at}, o bot vê quem tem horário no dia seguinte e ainda não confirmou, e escreve a mensagem para você aprovar.</p>
    {error && <p className="feedback" role="alert">{error}</p>}
    {info.reminder.on ? <p className="integration-success" role="status"><Check size={16} /> Ligado. Para pausar, abra Tarefas.</p>
      : info.bots.length === 0 ? <p className="company-missing">Antes, libere a Agenda Google para um bot em Integrações.</p>
        : <div className="agenda-remind"><select aria-label="Bot do lembrete" value={bot} onChange={event => setBot(event.target.value)}>
          {info.bots.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select>
        <button type="button" className="secondary" disabled={busy} onClick={() => void start()}>{busy ? 'Ligando…' : 'Ligar lembrete'}</button></div>}
  </section>
}

/** Agenda na administração. Carrega ao abrir, como a ficha. */
export function AgendaEditor({ inSpace }: { inSpace: boolean }) {
  const [info, setInfo] = useState<AgendaInfo | null>(null)
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState('')

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setError('')
    try {
      await action()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (info) void run(async () => {
      await agendaApi.save(info.rules)
      setInfo({ ...info, saved: true })
      setSaved(true)
    })
  }

  const heading = <><h2><CalendarClock size={18} /> Agenda</h2>
    <p className="muted">Com estas regras, os bots só oferecem horário livre. Marcar, remarcar e cancelar esperam o seu OK, conforme a autonomia do bot.</p></>
  if (!info) return <section className="bot-editor company-card">{heading}
    {error && <p className="feedback" role="alert">{error}</p>}
    <button type="button" className="secondary" disabled={busy} onClick={() => void run(async () => setInfo(await agendaApi.get()))}>{busy ? 'Abrindo…' : 'Ver e editar agenda'}</button>
  </section>

  const { rules } = info
  const change: Change = changes => { setInfo({ ...info, rules: { ...rules, ...changes } }); setSaved(false) }
  const count = (key: 'buffer' | 'notice_hours' | 'ahead_days', label: string, unit: string, min: number, max: number) =>
    <label className="agenda-number">{label}<span className="agenda-unit"><input type="number" min={min} max={max} required value={Number.isNaN(rules[key]) ? '' : rules[key]}
      onChange={event => change({ [key]: event.target.valueAsNumber })} /> {unit}</span></label>
  return <section className="bot-editor company-card agenda">{heading}
    <p className={info.connected ? 'integration-success' : 'company-missing'} role="status">{info.connected
      ? <><Check size={16} /> Agenda Google conectada: {info.email}{info.bots.length > 0 ? `. Bots que marcam: ${info.bots.map(item => item.name).join(', ')}` : '. Falta liberar para um bot em Integrações'}.</>
      : 'Para marcar de verdade, conecte o Google Agenda em Integrações e libere para um bot. Usa Calendly ou Cal.com? Conecte por lá: valem as regras do próprio serviço.'}</p>
    {!info.saved && <p className="muted">Começamos com o que está na ficha. Confira e salve.</p>}
    <form onSubmit={submit}>
      <Services rules={rules} change={change} />
      <Hours rules={rules} change={change} />
      <div className="agenda-numbers">
        {count('buffer', 'Intervalo entre clientes', 'min', 0, 240)}
        {count('notice_hours', 'Antecedência mínima', 'horas', 0, 720)}
        {count('ahead_days', 'Marca até', 'dias à frente', 1, 180)}
        <label className="agenda-number">Horário de<select value={rules.timezone} onChange={event => change({ timezone: event.target.value })}>
          {zones.map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
      </div>
      <label className="hatch-label">Endereço do atendimento presencial
        <input maxLength={200} value={rules.address} onChange={event => change({ address: event.target.value })} /></label>
      <label className="hatch-label">Regra para remarcar ou cancelar
        <input maxLength={300} placeholder="Ex.: Remarque até 24h antes sem custo." value={rules.cancel} onChange={event => change({ cancel: event.target.value })} />
        <small>O cliente lê esta frase no convite.</small></label>
      <label className="policy-toggle"><input type="checkbox" checked={rules.invite} onChange={event => change({ invite: event.target.checked })} />
        <span>Mandar convite do Google quando o cliente der o e-mail. Sai da conta {info.email ?? 'Google conectada'}, e o cliente vê esse endereço.</span></label>
      {error && <p className="feedback" role="alert">{error}</p>}
      {saved && <p className="integration-success" role="status"><Check size={16} /> Salvo. Os bots já usam na próxima mensagem.</p>}
      <button className="primary" disabled={busy || rules.windows.length === 0}>{busy ? 'Salvando…' : 'Salvar agenda'}</button>
    </form>
    <Simulation rules={rules} connected={info.connected} />
    {!inSpace && <Reminder info={info} onOn={() => setInfo({ ...info, reminder: { ...info.reminder, on: true } })} />}
  </section>
}
