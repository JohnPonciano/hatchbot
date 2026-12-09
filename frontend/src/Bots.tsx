import { Check, Globe, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, errorMessage } from './api'
import type { Bot, BotInput, ModelTier, Routine } from './api'
import { useBrowserStatus } from './BrowserPanel'
import { focusOptions, focuses, modelTiers, tierOptions, toneOptions, tones } from './catalog'
import { MachineSection } from './Dev'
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

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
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

const CHECK_OPTIONS = [0, 15, 30, 60, 180]

function checkLabel(minutes: number) {
  if (minutes === 0) return 'Desligado'
  if (minutes % 60 === 0) return minutes === 60 ? 'A cada hora' : `A cada ${minutes / 60} horas`
  return `A cada ${minutes} minutos`
}

/** Conferência periódica: o bot liga o computador, vê se chegou mensagem nova e desliga. */
function ComputerCheck({ botId, botName }: { botId: string; botName: string }) {
  const [routine, setRoutine] = useState<Routine | null>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    api.routines(controller.signal, botId)
      .then(list => setRoutine(list.find(item => item.action === 'check_computer') ?? null))
      .catch(() => { if (!controller.signal.aborted) setRoutine(null) })
    return () => controller.abort()
  }, [botId])

  const value = routine?.active ? routine.interval_minutes : 0
  const options = CHECK_OPTIONS.includes(value) ? CHECK_OPTIONS : [...CHECK_OPTIONS, value].sort((a, b) => a - b)

  async function change(minutes: number) {
    setBusy(true)
    setError('')
    try {
      if (minutes > 0) setRoutine(await api.createRoutine(botId, 'check_computer', minutes))
      else if (routine) {
        await api.toggleRoutine(routine.id, false)
        setRoutine({ ...routine, active: false })
      }
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  return <div className="computer-check">
    <label>Conferir o WhatsApp sozinho
      <select value={value} disabled={busy || routine === undefined}
        onChange={event => void change(Number(event.target.value))}>
        {options.map(minutes => <option key={minutes} value={minutes}>{checkLabel(minutes)}</option>)}
      </select>
    </label>
    <small className="muted">{botName} liga o computador, vê se chegou mensagem nova e desliga. Não abre conversa e nunca responde sozinho.</small>
    {routine?.active && routine.last_error && <small className="task-error">{routine.last_error}</small>}
    {error && <small className="task-error">{error}</small>}
  </div>
}
