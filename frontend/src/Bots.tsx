import { Check, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, errorMessage } from './api'
import type { Bot, BotInput, GooglePluginStatus, GoogleProduct, ModelTier, SkillInfo } from './api'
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

const BOT_GOOGLE_SERVICES: { id: GoogleProduct; name: string; logo: string }[] = [
  { id: 'gmail', name: 'Gmail', logo: '/icons/plugins/gmail.svg' },
  { id: 'agenda', name: 'Google Agenda', logo: '/icons/plugins/googlecalendar.svg' },
  { id: 'drive', name: 'Google Drive', logo: '/icons/plugins/googledrive.svg' },
  { id: 'docs', name: 'Google Docs', logo: '/icons/plugins/googledocs.svg' },
  { id: 'sheets', name: 'Google Sheets', logo: '/icons/plugins/googlesheets.svg' },
  { id: 'slides', name: 'Google Slides', logo: '/icons/plugins/googleslides.svg' },
  { id: 'tasks', name: 'Google Tarefas', logo: '/icons/plugins/googletasks.svg' },
]

/** Plugins Google deste bot: liga/desliga por serviço, salvo na hora (como a autonomia). */
function BotPluginsPanel({ bot }: { bot: Bot }) {
  const [google, setGoogle] = useState<GooglePluginStatus | null>(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    api.googlePlugin(controller.signal).then(setGoogle).catch(() => undefined)
    return () => controller.abort()
  }, [])

  async function toggle(product: GoogleProduct, enabled: boolean) {
    setBusy(product)
    setError('')
    try {
      await api.googleBotAccess(bot.id, enabled, product)
      setGoogle(status => {
        if (!status) return status
        const current = status.bot_products[bot.id] ?? []
        const products = enabled ? [...new Set([...current, product])] : current.filter(item => item !== product)
        const bot_products = { ...status.bot_products, [bot.id]: products }
        if (!products.length) delete bot_products[bot.id]
        return { ...status, bot_products, bot_ids: Object.keys(bot_products) }
      })
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy('')
    }
  }

  return <fieldset className="drawer-section bot-plugins"><legend>Plugins Google deste bot</legend>
    <p className="tier-hint">O que {bot.name} pode ler e alterar, serviço por serviço. Alterações pedem aprovação no chat (ou seguem a regra salva dela).</p>
    {!google && <p className="muted">Carregando…</p>}
    {google && !google.connected && <p className="tier-hint">Conecte sua Conta Google em Integrações › Plugins para liberar estes serviços.</p>}
    {google?.connected && BOT_GOOGLE_SERVICES.map(service => {
      const ready = google.products?.[service.id] ?? false
      const enabled = google.bot_products[bot.id]?.includes(service.id) ?? false
      return <label key={service.id} className={`plugin-switch-row${ready ? '' : ' off'}`}>
        <span className="plugin-service-name">
          <span className="plugin-icon plugin-tile brand small"><img src={service.logo} alt="" width={18} height={18} /></span>
          {service.name}{!ready && <small> · não conectado</small>}
        </span>
        <input type="checkbox" className="plugin-switch" checked={enabled}
          disabled={!ready || !!busy} aria-label={`Permitir ${service.name} para ${bot.name}`}
          onChange={event => void toggle(service.id, event.target.checked)} />
      </label>
    })}
    {error && <p role="alert" className="feedback">{error}</p>}
  </fieldset>
}

type BotSystem = {
  id: string; name: string; url: string; last_login_at: string | null; created_at: string
}

/** Sistemas da pessoa para este bot (intranet, sistema da clínica...): o login
 * acontece no navegador local deste PC; o ZaiZai nunca vê nem guarda a senha. */
function BotSystemsPanel({ bot }: { bot: Bot }) {
  const [systems, setSystems] = useState<BotSystem[]>([])
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    api.botSystems(bot.id, controller.signal).then(setSystems).catch(() => undefined)
    return () => controller.abort()
  }, [bot.id])

  async function add() {
    setBusy('add')
    setError('')
    setNotice('')
    try {
      const created = await api.createBotSystem(bot.id, { name: name.trim(), url: url.trim() })
      setSystems(current => [...current, created])
      setName('')
      setUrl('')
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy('')
    }
  }

  async function openNow(system: BotSystem) {
    setBusy(system.id)
    setError('')
    setNotice('')
    try {
      const opened = await api.openBotSystem(bot.id, system.id)
      setSystems(current => current.map(item => item.id === system.id
        ? { ...item, last_login_at: opened.last_login_at } : item))
      setNotice(`Navegador de ${bot.name} aberto neste computador em ${system.name} — faça login lá, uma vez só.`)
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy('')
    }
  }

  async function remove(system: BotSystem) {
    setBusy(system.id)
    setError('')
    try {
      await api.deleteBotSystem(bot.id, system.id)
      setSystems(current => current.filter(item => item.id !== system.id))
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy('')
    }
  }

  return <fieldset className="drawer-section"><legend>Sistemas conectados</legend>
    <p className="tier-hint">
      Cadastre os sistemas que você já usa (a intranet da clínica, o sistema da oficina…).
      {' '}{bot.name} procura neles pelo navegador do seu computador, com o seu login já feito lá —
      a senha fica só no seu PC e o ZaiZai nunca a vê. Sistemas da rede local precisam do app desktop aberto.
    </p>
    {systems.map(system => <div key={system.id} className="plugin-switch-row">
      <span className="plugin-service-name">
        {system.name}<small> · {system.url} · {system.last_login_at
          ? `logado em ${new Date(system.last_login_at).toLocaleString('pt-BR')}`
          : 'ainda não logado'}</small>
      </span>
      <button className="secondary small" type="button" disabled={busy === system.id}
        onClick={() => void openNow(system)}>Entrar agora</button>
      <button className="text-button danger-text" type="button" disabled={busy === system.id}
        onClick={() => void remove(system)}>Remover</button>
    </div>)}
    {/* Sem <form>: este painel vive dentro do formulário de configurações do bot;
        um submit aqui salvaria o perfil e fecharia a gaveta junto. */}
    <div className="bot-system-add">
      <label>Nome<input value={name} maxLength={80} disabled={busy === 'add'}
        onChange={event => setName(event.target.value)}
        onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); void add() } }}
        placeholder="Ex.: Sistema da clínica" /></label>
      <label>Endereço<input value={url} maxLength={2048} disabled={busy === 'add'}
        onChange={event => setUrl(event.target.value)}
        onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); void add() } }}
        placeholder="Ex.: http://192.168.0.10:8080" /></label>
      <button className="primary small" type="button" disabled={busy === 'add' || !name.trim() || !url.trim()}
        onClick={() => void add()}>
        {busy === 'add' ? 'Adicionando…' : 'Adicionar sistema'}
      </button>
    </div>
    {notice && <p role="status" className="feedback">{notice}</p>}
    {error && <p role="alert" className="feedback">{error}</p>}
  </fieldset>
}

/** Painel lateral com as configurações do bot: carinha, papel, tom, instruções e apps. */
export function BotSettings({ bot, saving, save, close, onAutonomyChange, onComputerAccessChange }: {
  bot: Bot; saving: boolean; save: (input: BotInput, id?: string) => Promise<boolean>;
  close: () => void; onAutonomyChange: (enabled: boolean) => void;
  onComputerAccessChange?: (enabled: boolean) => void;
}) {
  const [profile, setProfile] = useState<BotInput>({
    name: bot.name, focus: bot.focus, tone: bot.tone, color: bot.color, shape: bot.shape, instructions: bot.instructions,
    model_tier: bot.model_tier ?? 'equilibrado', skills: bot.skills ?? [],
  })
  const [autonomy, setAutonomy] = useState(bot.external_autonomy ?? false)
  const [autonomyBusy, setAutonomyBusy] = useState(false)
  const [autonomyError, setAutonomyError] = useState('')
  const [computerAccess, setComputerAccess] = useState(bot.computer_enabled ?? true)
  const [computerBusy, setComputerBusy] = useState(false)
  const [computerError, setComputerError] = useState('')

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

  async function chooseComputerAccess(enabled: boolean) {
    setComputerBusy(true)
    setComputerError('')
    try {
      const saved = await api.setBotComputerAccess(bot.id, enabled)
      setComputerAccess(saved.computer_enabled)
      onComputerAccessChange?.(saved.computer_enabled)
    } catch (error) { setComputerError(errorMessage(error)) }
    finally { setComputerBusy(false) }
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
          <label><input type="checkbox" checked={computerAccess}
            disabled={computerBusy} onChange={event => void chooseComputerAccess(event.target.checked)} />
            Usar o meu computador (app desktop): navegador local, pastas liberadas e sistemas daqui</label>
          {computerError && <p role="alert" className="feedback">{computerError}</p>}
          <p className="tier-hint">Desligado, este Zaibot nunca usa o seu PC — mesmo com o app conectado. O que ele lê no computador passa pela IA na nuvem.</p>
        </fieldset>
        <BotMcpPicker botId={bot.id} botName={bot.name} />
        <BotPluginsPanel bot={bot} />
        <BotSystemsPanel bot={bot} />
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
