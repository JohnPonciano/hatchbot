import { Check, Globe, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, errorMessage } from './api'
import type { Bot, BotInput, ModelTier, Routine } from './api'
import { useBrowserStatus } from './BrowserPanel'
import { checkApps, checkTargetLabel, focusOptions, focuses, modelTiers, tierOptions, toneOptions, tones } from './catalog'
import { MachineSection } from './Dev'
import { useVoiceConfig, useVoicePrefs, VoiceChooser } from './Voice'
import { BotMcpPicker } from './Mcp'

/** Créditos por resposta típica de cada nível, vindos do servidor. */
export function useTierCosts() {
  const [costs, setCosts] = useState<Partial<Record<ModelTier, number>>>({})
  const [byok, setByok] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    api.credits(controller.signal)
      .then(status => {
        setCosts(Object.fromEntries(status.tiers.map(tier => [tier.id, tier.per_reply])))
        setByok(status.mode === 'byok')
      })
      .catch(() => undefined)
    return () => controller.abort()
  }, [])
  return { costs, byok }
}

const decimal = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1 })

export function TierPicker({ value, onChange }: { value: ModelTier; onChange: (tier: ModelTier) => void }) {
  const { costs, byok } = useTierCosts()
  return <fieldset className="drawer-section tier-picker"><legend>Nível do modelo</legend>
    <div className="tier-options" role="radiogroup" aria-label="Nível do modelo">
      {tierOptions.map(tier => <label key={tier} className={`tier-option ${value === tier ? 'selected' : ''}`}>
        <input type="radio" name="model_tier" value={tier} checked={value === tier} onChange={() => onChange(tier)} />
        <strong>{modelTiers[tier].label}</strong>
        <small>{byok ? 'Sua chave de IA' : costs[tier] !== undefined ? `≈ ${decimal.format(costs[tier])} crédito${costs[tier] === 1 ? '' : 's'} por resposta` : '\u00a0'}</small>
      </label>)}
    </div>
    <p className="tier-hint">{modelTiers[value].hint}</p>
  </fieldset>
}
import { Creature } from './Egg'
import { LookPicker } from './Hatch'

/** Painel lateral com as configurações do bot: carinha, papel, tom, instruções e apps. */
export function BotSettings({ bot, saving, save, close, browse }: {
  bot: Bot; saving: boolean; save: (input: BotInput, id?: string) => Promise<boolean>; close: () => void; browse: () => void;
}) {
  const [profile, setProfile] = useState<BotInput>({
    name: bot.name, focus: bot.focus, tone: bot.tone, color: bot.color, shape: bot.shape, instructions: bot.instructions,
    model_tier: bot.model_tier ?? 'equilibrado',
  })
  const { status } = useBrowserStatus(bot.id)
  const connected = status?.apps.filter(app => app.connected) ?? []
  const voice = useVoiceConfig()
  const voicePrefs = useVoicePrefs(bot.id, !!voice?.enabled)
  const [voiceError, setVoiceError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (voicePrefs.prefs && voicePrefs.changed) {
      try {
        await api.saveVoicePrefs(bot.id, voicePrefs.prefs)
      } catch (error) {
        setVoiceError(errorMessage(error))
        return
      }
    }
    if (await save(profile, bot.id)) close()
  }

  return <div className="drawer-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) close() }}>
    <aside className="drawer" role="dialog" aria-modal="true" aria-label={`Configurações de ${bot.name}`}>
      <header className="drawer-header">
        <strong>Configurações</strong>
        <button className="icon-button" aria-label="Fechar" onClick={close}><X size={18} /></button>
      </header>
      <form className="drawer-body login-form" onSubmit={submit}>
        <div className="drawer-hero">
          <Creature shape={profile.shape} color={profile.color} size={96} />
          <strong>{profile.name || bot.name}</strong>
        </div>
        <fieldset className="drawer-section"><legend>Carinha</legend>
          <LookPicker value={profile} onChange={look => setProfile({ ...profile, ...look })} />
        </fieldset>
        <label>Nome<input value={profile.name} maxLength={48} required
          onChange={event => setProfile({ ...profile, name: event.target.value })} /></label>
        <label>Trabalho<select value={profile.focus} onChange={event => {
          const focus = focusOptions.find(value => value === event.target.value)
          if (focus) setProfile({ ...profile, focus })
        }}>
          {focusOptions.map(value => <option key={value} value={value}>{focuses[value].label}</option>)}
        </select></label>
        <label>Tom<select value={profile.tone} onChange={event => {
          const tone = toneOptions.find(value => value === event.target.value)
          if (tone) setProfile({ ...profile, tone })
        }}>
          {toneOptions.map(value => <option key={value} value={value}>{tones[value].label}</option>)}
        </select></label>
        <label>Instruções<textarea value={profile.instructions} maxLength={1500} rows={4} required
          onChange={event => setProfile({ ...profile, instructions: event.target.value })} /></label>
        <TierPicker value={profile.model_tier ?? 'equilibrado'} onChange={model_tier => setProfile({ ...profile, model_tier })} />
        {voice?.enabled && <div className="drawer-section voice-settings">
          <span className="drawer-label">Voz nas ligações</span>
          {voicePrefs.prefs
            ? <VoiceChooser config={voice} value={voicePrefs.prefs} onChange={value => { setVoiceError(''); voicePrefs.setPrefs(value) }} />
            : <p className="loading">Carregando…</p>}
          <p className="voice-picker-note">Ao escolher, você ouve uma amostra. Vale para as próximas ligações com {profile.name || bot.name}.</p>
          {voiceError && <p className="call-problem">{voiceError}</p>}
        </div>}
        <div className="drawer-section">
          <span className="drawer-label">Computador do bot</span>
          <p className="drawer-apps"><Globe size={14} /> {connected.length ? connected.map(app => app.name).join(', ') : 'Nenhum app conectado ainda'}</p>
          <button className="secondary" type="button" onClick={browse}><Globe size={15} /> Abrir navegador de {bot.name}</button>
          <ComputerCheck botId={bot.id} botName={bot.name} />
        </div>
        <BotMcpPicker botId={bot.id} botName={bot.name} />
        <MachineSection botId={bot.id} />
        <div className="drawer-actions">
          <button className="primary" disabled={saving || !profile.name.trim() || !profile.instructions.trim()}>
            <Check size={17} /> {saving ? 'Salvando…' : 'Salvar'}
          </button>
          <button className="text-button" type="button" disabled={saving} onClick={close}>Cancelar</button>
        </div>
      </form>
    </aside>
  </div>
}

const CHECK_OPTIONS = [15, 30, 60, 180]
const OTHER_SITE = 'site'

function checkLabel(minutes: number) {
  if (minutes % 60 === 0) return minutes === 60 ? 'A cada hora' : `A cada ${minutes / 60} horas`
  return `A cada ${minutes} minutos`
}

/** Conferência periódica: o bot liga o computador, vê se algo mudou num item e desliga. */
function ComputerCheck({ botId, botName }: { botId: string; botName: string }) {
  const [routines, setRoutines] = useState<Routine[]>()
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [pick, setPick] = useState('whatsapp')
  const [url, setUrl] = useState('')
  const [minutes, setMinutes] = useState(30)

  useEffect(() => {
    const controller = new AbortController()
    api.routines(controller.signal, botId)
      .then(list => setRoutines(list.filter(item => item.action === 'check_computer')))
      .catch(() => { if (!controller.signal.aborted) setRoutines([]) })
    return () => controller.abort()
  }, [botId])

  function keep(updated: Routine) {
    setRoutines(list => [...(list ?? []).filter(item => item.id !== updated.id), updated]
      .sort((a, b) => checkTargetLabel(a.target).localeCompare(checkTargetLabel(b.target))))
  }

  async function act(key: string, work: () => Promise<void>) {
    setBusy(key)
    setError('')
    try {
      await work()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy('')
    }
  }

  const target = pick === OTHER_SITE ? url.trim() : pick
  const watching = new Set((routines ?? []).filter(item => item.active).map(item => item.target))

  return <div className="computer-check">
    <span className="drawer-label">Conferir sozinho</span>
    <small className="muted">{botName} liga o computador de tempos em tempos, vê se algo mudou e desliga. Não abre conversa e nunca responde sozinho.</small>
    {routines === undefined ? <small className="muted">Carregando…</small>
      : routines.map(routine => <div key={routine.id} className="check-row">
        <strong>{checkTargetLabel(routine.target)}</strong>
        <select aria-label={`Intervalo de ${checkTargetLabel(routine.target)}`} value={routine.interval_minutes}
          disabled={!!busy || !routine.active}
          onChange={event => void act(routine.id, async () => keep(await api.createRoutine(botId, 'check_computer', Number(event.target.value), routine.target)))}>
          {(CHECK_OPTIONS.includes(routine.interval_minutes) ? CHECK_OPTIONS : [...CHECK_OPTIONS, routine.interval_minutes].sort((a, b) => a - b))
            .map(value => <option key={value} value={value}>{checkLabel(value)}</option>)}
        </select>
        <button type="button" className="text-button" disabled={!!busy}
          onClick={() => void act(routine.id, async () => {
            if (routine.active) {
              await api.toggleRoutine(routine.id, false)
              keep({ ...routine, active: false })
            } else keep(await api.createRoutine(botId, 'check_computer', routine.interval_minutes, routine.target))
          })}>
          {routine.active ? 'Pausar' : 'Retomar'}
        </button>
        {routine.active && routine.last_error && <small className="task-error">{routine.last_error}</small>}
      </div>)}
    <div className="check-row">
      <select aria-label="O que conferir" value={pick} onChange={event => setPick(event.target.value)}>
        {Object.entries(checkApps).map(([id, name]) => <option key={id} value={id} disabled={watching.has(id)}>{name}</option>)}
        <option value={OTHER_SITE}>Outro site…</option>
      </select>
      <select aria-label="Intervalo" value={minutes} onChange={event => setMinutes(Number(event.target.value))}>
        {CHECK_OPTIONS.map(value => <option key={value} value={value}>{checkLabel(value)}</option>)}
      </select>
      <button type="button" className="secondary" disabled={!!busy || !target || watching.has(target)}
        onClick={() => void act('new', async () => {
          keep(await api.createRoutine(botId, 'check_computer', minutes, target))
          setUrl('')
        })}>
        {busy === 'new' ? 'Adicionando…' : 'Adicionar'}
      </button>
      {pick === OTHER_SITE && <input type="url" placeholder="https://site.com/pagina" value={url} maxLength={500}
        aria-label="Endereço do site" onChange={event => setUrl(event.target.value)} />}
    </div>
    {error && <small className="task-error">{error}</small>}
  </div>
}
