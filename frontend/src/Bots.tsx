import { Check, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, errorMessage } from './api'
import type { Bot, BotInput, ModelTier, SkillInfo } from './api'
import { focusOptions, focuses, modelTiers, tierOptions, toneOptions, tones } from './catalog'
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

/** Escolha de skills específicas do bot; sem escolher, o ZaiZai combina pelas instruções. */
export function SkillPicker({ value, onChange }: { value: string[]; onChange: (skills: string[]) => void }) {
  const [catalog, setCatalog] = useState<SkillInfo[] | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    api.skills(controller.signal).then(view => { if (!controller.signal.aborted) setCatalog(view.skills) }).catch(() => undefined)
    return () => controller.abort()
  }, [])
  const universal = catalog?.find(skill => skill.universal)
  const specifics = catalog?.filter(skill => !skill.universal) ?? []
  function toggle(id: string, on: boolean) {
    const next = on ? [...value, id] : value.filter(item => item !== id)
    onChange(next.slice(0, 3))
  }
  return <fieldset className="drawer-section skill-picker"><legend>Skills deste bot</legend>
    {universal && <label><input type="checkbox" checked disabled />
      <span><strong>Verificação e parada segura</strong><small>Sempre ligada, em todos os bots</small></span></label>}
    {specifics.map(skill => <label key={skill.id}>
      <input type="checkbox" checked={value.includes(skill.id)}
        onChange={event => toggle(skill.id, event.target.checked)} />
      <span><strong>{skill.id}</strong><small>{skill.description}</small></span>
    </label>)}
    {!catalog && <p className="muted">Carregando skills…</p>}
    <p className="tier-hint">Escolha até 3 para montar este agente sob medida. Sem escolher nenhuma,
      combinamos automaticamente pelo trabalho descrito nas instruções. As escolhidas entram no
      briefing do bot e viajam junto se ele virar template no Marketplace.</p>
  </fieldset>
}

/** Painel lateral com as configurações do bot: carinha, papel, tom, instruções e apps. */
export function BotSettings({ bot, saving, save, close, onAutonomyChange }: {
  bot: Bot; saving: boolean; save: (input: BotInput, id?: string) => Promise<boolean>;
  close: () => void; onAutonomyChange: (enabled: boolean) => void;
}) {
  const [profile, setProfile] = useState<BotInput>({
    name: bot.name, focus: bot.focus, tone: bot.tone, color: bot.color, shape: bot.shape, instructions: bot.instructions,
    model_tier: bot.model_tier ?? 'equilibrado', skills: bot.skills ?? [],
  })
  const [autonomy, setAutonomy] = useState(bot.external_autonomy ?? false)
  const [autonomyBusy, setAutonomyBusy] = useState(false)
  const [autonomyError, setAutonomyError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (await save(profile, bot.id)) close()
  }

  async function chooseAutonomy(enabled: boolean) {
    if (enabled && !window.confirm(`Permitir que ${bot.name} envie mensagens, altere dados e publique código (inclusive na branch base) sem pedir aprovação em cada ação? Você pode revogar isso aqui a qualquer momento.`)) return
    setAutonomyBusy(true)
    setAutonomyError('')
    try {
      const saved = await api.setBotAutonomy(bot.id, enabled)
      setAutonomy(saved.external_autonomy)
      onAutonomyChange(saved.external_autonomy)
    } catch (error) { setAutonomyError(errorMessage(error)) }
    finally { setAutonomyBusy(false) }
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
        <label>Instruções<textarea value={profile.instructions} maxLength={4000} rows={4} required
          onChange={event => setProfile({ ...profile, instructions: event.target.value })} /></label>
        <SkillPicker value={profile.skills ?? []} onChange={skills => setProfile({ ...profile, skills })} />
        <TierPicker value={profile.model_tier ?? 'equilibrado'} onChange={model_tier => setProfile({ ...profile, model_tier })} />
        <fieldset className="drawer-section"><legend>Ações externas</legend>
          <p className="tier-hint">Escolha como {bot.name} usa navegador, ferramentas conectadas e publicação. A mudança é salva na hora e vale apenas para este Zaibot.</p>
          <label><input type="radio" name="external_autonomy" checked={!autonomy}
            disabled={autonomyBusy} onChange={() => void chooseAutonomy(false)} /> Pedir minha aprovação antes de enviar ou alterar algo (padrão)</label>
          <label><input type="radio" name="external_autonomy" checked={autonomy}
            disabled={autonomyBusy} onChange={() => void chooseAutonomy(true)} /> Autonomia para enviar, alterar e publicar sem confirmação por ação</label>
          {autonomyError && <p role="alert" className="feedback">{autonomyError}</p>}
        </fieldset>
        <BotMcpPicker botId={bot.id} botName={bot.name} />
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
