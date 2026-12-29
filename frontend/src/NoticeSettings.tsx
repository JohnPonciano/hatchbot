import { Bell, X } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { errorMessage } from './api'
import { noticesApi } from './goalsApi'
import type { NoticePrefs, NoticeTopic } from './goalsApi'
import './goals.css'

const topics: { id: NoticeTopic; title: string; hint: string }[] = [
  { id: 'goal', title: 'Meta atrasada', hint: 'Ou sem número novo há mais de uma semana.' },
  { id: 'waiting', title: 'Cliente esperando resposta', hint: 'Conversas não lidas no WhatsApp conectado.' },
  { id: 'approval', title: 'Pedido parado esperando você', hint: 'Depois de um dia sem o seu OK.' },
  { id: 'idea', title: 'Ideias para o negócio', hint: 'Uma por semana. Gasta créditos, porque um bot pensa nela.' },
]
const hours = Array.from({ length: 24 }, (_, hour) => hour)

/** Quando a equipe pode chamar a pessoa sem ser perguntada. Cada mudança já fica salva. */
export function NoticeSettings({ readOnly }: { readOnly: boolean }) {
  const [prefs, setPrefs] = useState<NoticePrefs | null>(null)
  const [error, setError] = useState('')
  const [loader] = useState(() => (element: HTMLElement | null) => {
    if (element) noticesApi.prefs().then(setPrefs).catch(failure => setError(errorMessage(failure)))
  })

  async function change(next: Partial<NoticePrefs>) {
    if (!prefs) return
    setError('')
    setPrefs({ ...prefs, ...next })
    try {
      setPrefs(await noticesApi.save({ ...prefs, ...next }))
    } catch (failure) {
      setPrefs(prefs)
      setError(errorMessage(failure))
    }
  }
  function mute(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const word = String(new FormData(form).get('word') ?? '').trim()
    if (!prefs || word.length < 2) return
    form.reset()
    void change({ muted: [...prefs.muted, word] })
  }
  const off = readOnly || !prefs?.enabled

  return <div className="bot-editor notice-settings" ref={loader}>
    <h2><Bell size={18} /> Avisos</h2>
    <p className="muted">Quando a equipe pode chamar você sem ser perguntada. Vigias e conexão caída avisam na hora, à parte daqui.</p>
    {error && <p className="feedback" role="alert">{error}</p>}
    {!prefs ? !error && <p className="muted loading">Carregando…</p> : <>
      <label className="plugin-switch-row"><span>Avisar sem eu pedir<small>No máximo um por dia, sempre com o motivo.</small></span>
        <input type="checkbox" className="plugin-switch" checked={prefs.enabled} disabled={readOnly} onChange={event => void change({ enabled: event.target.checked })} /></label>
      <fieldset disabled={off} className={off ? 'off' : ''}>
        <legend>Pode me avisar sobre</legend>
        {topics.map(topic => <label key={topic.id} className="plugin-switch-row"><span>{topic.title}<small>{topic.hint}</small></span>
          <input type="checkbox" className="plugin-switch" checked={prefs.topics.includes(topic.id)} disabled={off}
            onChange={event => void change({ topics: event.target.checked ? [...prefs.topics, topic.id] : prefs.topics.filter(id => id !== topic.id) })} /></label>)}
        <label className="notice-line"><span>Meta: avisar a partir de</span>
          <select value={prefs.late_percent} onChange={event => void change({ late_percent: Number(event.target.value) })}>
            {[...new Set([5, 10, 15, 20, 30, prefs.late_percent])].sort((a, b) => a - b).map(value => <option key={value} value={value}>{value}% de atraso</option>)}</select></label>
      </fieldset>
      <fieldset disabled={off} className={off ? 'off' : ''}>
        <legend>Quando</legend>
        <label className="notice-line"><span>Dias</span><select value={prefs.days} onChange={event => void change({ days: event.target.value as NoticePrefs['days'] })}>
          <option value="mon-fri">Segunda a sexta</option><option value="mon-sat">Segunda a sábado</option><option value="every">Todo dia</option></select></label>
        <div className="notice-line"><span>Horário</span><span className="notice-hours">
          <select aria-label="Das" value={prefs.start_hour} onChange={event => void change({ start_hour: Number(event.target.value) })}>
            {hours.filter(hour => hour < prefs.end_hour).map(hour => <option key={hour} value={hour}>{hour}h</option>)}</select> às
          <select aria-label="Até" value={prefs.end_hour} onChange={event => void change({ end_hour: Number(event.target.value) })}>
            {hours.filter(hour => hour > prefs.start_hour).map(hour => <option key={hour} value={hour}>{hour}h</option>)}</select></span></div>
      </fieldset>
      <fieldset disabled={off} className={off ? 'off' : ''}>
        <legend>Nunca fale de</legend>
        {prefs.muted.length > 0 && <ul className="notice-muted">{prefs.muted.map(word => <li key={word}>{word}
          <button type="button" className="icon-button" aria-label={`Tirar ${word}`} onClick={() => void change({ muted: prefs.muted.filter(item => item !== word) })}><X size={14} /></button></li>)}</ul>}
        <form className="notice-line" onSubmit={mute}><input name="word" aria-label="Assunto para nunca citar" maxLength={60} placeholder="Ex.: concorrentes" /><button className="secondary small">Adicionar</button></form>
      </fieldset>
    </>}
  </div>
}
