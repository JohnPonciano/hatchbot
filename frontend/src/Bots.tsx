import { Blocks, BookOpen, Check, Plus, ShieldCheck, Smile, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, errorMessage } from './api'
import type { AutonomyLevel, Bot, BotInput, ModelTier, SkillInfo } from './api'
import { autonomyLevels, autonomyOptions, focusOptions, focuses, modelTiers, skillGroups, skillHints, skillLabels, tierOptions, toneOptions, tones } from './catalog'
import { Creature } from './Egg'
import { LookPicker } from './Hatch'
import { BotMcpPicker } from './Mcp'
import { Logo } from './Plugins'
import { SiteLogins } from './SiteLogins'
import { loadTools, setBot } from './pluginApps'
import type { Tool } from './pluginApps'
import './settings.css'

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
  return <fieldset className="settings-block tier-picker"><legend>Modelo de IA</legend>
    <div className="tier-options" role="radiogroup" aria-label="Nível do modelo">
      {tierOptions.map(tier => <label key={tier} className={`tier-option ${value === tier ? 'selected' : ''}`}>
        <input type="radio" name="model_tier" value={tier} checked={value === tier} onChange={() => onChange(tier)} />
        <strong>{modelTiers[tier].label}</strong>
        <small>{byok ? 'Sua chave de IA' : tier === 'auto' ? 'Conforme o pedido' : costs[tier] !== undefined ? `≈ ${decimal.format(costs[tier])} crédito${costs[tier] === 1 ? '' : 's'} por resposta` : '\u00a0'}</small>
      </label>)}
    </div>
    <p className="tier-hint">{modelTiers[value].hint}</p>
  </fieldset>
}

/** Skills sempre ligadas neste bot; as outras ele abre sozinho quando o pedido combina. */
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
  return <fieldset className="settings-block"><legend>Habilidades</legend>
    <p className="settings-hint">O bot já abre sozinho a que o pedido precisa. Marque até 3 para ficarem sempre ligadas neste bot.</p>
    {!catalog && <p className="muted">Carregando habilidades…</p>}
    {catalog && skillGroups.map(group => <details key={group.id} className="skill-group-list"
      open={specifics.some(skill => skill.group === group.id && value.includes(skill.id))}>
      <summary>{group.label}</summary>
      <ul className="settings-list">
      {specifics.filter(skill => skill.group === group.id).map(skill => <li key={skill.id}><label className="plugin-switch-row">
        <span className="settings-row-text"><strong>{skillLabels[skill.id] ?? skill.id}</strong><small>{skillHints[skill.id] ?? skill.description}</small></span>
        <input type="checkbox" className="plugin-switch" checked={value.includes(skill.id)} disabled={value.length >= 3 && !value.includes(skill.id)}
          onChange={event => toggle(skill.id, event.target.checked)} />
      </label></li>)}
      </ul>
    </details>)}
    {universal && <p className="settings-hint"><ShieldCheck size={14} aria-hidden="true" /> {skillLabels[universal.id] ?? universal.id}: sempre ligada, em todos os bots.</p>}
  </fieldset>
}

/** Ferramentas conectadas à conta que este bot pode usar. Salva na hora. */
function BotToolsPanel({ bot, openIntegrations }: { bot: Bot; openIntegrations: () => void }) {
  const [tools, setTools] = useState<Tool[] | null>(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    loadTools(controller.signal).then(result => { if (!controller.signal.aborted) setTools(result.tools.filter(tool => tool.connected)) })
      .catch(failure => { if (!controller.signal.aborted) setError(errorMessage(failure)) })
    return () => controller.abort()
  }, [])

  async function toggle(tool: Tool, enabled: boolean) {
    const mark = (on: boolean) => setTools(current => current?.map(item => item.id !== tool.id ? item
      : { ...item, bots: on ? [...item.bots, bot.id] : item.bots.filter(id => id !== bot.id) }) ?? null)
    mark(enabled)
    setBusy(tool.id)
    setError('')
    try {
      await setBot(tool, bot.id, enabled)
    } catch (failure) {
      // O servidor recusou: a chave volta como estava.
      mark(!enabled)
      setError(errorMessage(failure))
    } finally {
      setBusy('')
    }
  }

  return <section className="settings-block"><h3>Ferramentas conectadas</h3>
    {tools?.length === 0 && <p className="settings-hint">Você ainda não conectou nenhuma. Conecte e-mail, agenda, Notion e outras em Integrações.</p>}
    {!tools && !error && <p className="muted" role="status">Carregando ferramentas…</p>}
    {!!tools?.length && <ul className="settings-list">{tools.map(tool => <li key={tool.id}><label className="plugin-switch-row">
      <span className="settings-tool"><Logo tool={tool} /><span className="settings-row-text"><strong>{tool.name}</strong>
        <small>{tool.error ? 'Precisa reconectar em Integrações' : tool.detail}</small></span></span>
      <input type="checkbox" className="plugin-switch" checked={tool.bots.includes(bot.id)} disabled={!!busy} aria-label={`Permitir ${tool.name} para ${bot.name}`}
        onChange={event => void toggle(tool, event.target.checked)} />
    </label></li>)}</ul>}
    {error && <p role="alert" className="form-error">{error}</p>}
    <button type="button" className="secondary small settings-more" onClick={openIntegrations}><Plus size={15} /> Conectar ferramenta</button>
  </section>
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

  return <section className="settings-block"><h3>Sistemas do seu computador</h3>
    <p className="settings-hint">Intranet, sistema da clínica ou da oficina. {bot.name} usa o navegador do seu PC com o login já feito lá, e o ZaiZai nunca vê a senha. Precisa do app desktop aberto.</p>
    {systems.length > 0 && <ul className="settings-list">{systems.map(system => <li key={system.id} className="settings-system">
      <span className="settings-row-text"><strong>{system.name}</strong><small>{system.url}</small>
        <small>{system.last_login_at ? `Último login em ${new Date(system.last_login_at).toLocaleString('pt-BR')}` : 'Ainda sem login'}</small></span>
      <button className="secondary small" type="button" disabled={busy === system.id} onClick={() => void openNow(system)}>Entrar agora</button>
      <button className="icon-button" type="button" disabled={busy === system.id} aria-label={`Remover ${system.name}`} title="Remover" onClick={() => void remove(system)}><X size={16} /></button>
    </li>)}</ul>}
    {/* Sem <form>: este painel vive dentro do formulário de configurações do bot;
        um submit aqui salvaria o perfil e fecharia o painel junto. */}
    <div className="settings-pair">
      <label className="settings-field">Nome<input value={name} maxLength={80} disabled={busy === 'add'}
        onChange={event => setName(event.target.value)}
        onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); void add() } }}
        placeholder="Sistema da clínica" /></label>
      <label className="settings-field">Endereço<input value={url} maxLength={2048} disabled={busy === 'add'}
        onChange={event => setUrl(event.target.value)}
        onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); void add() } }}
        placeholder="http://192.168.0.10:8080" /></label>
    </div>
    <button className="secondary small settings-more" type="button" disabled={busy === 'add' || !name.trim() || !url.trim()}
      onClick={() => void add()}><Plus size={15} /> {busy === 'add' ? 'Adicionando…' : 'Adicionar sistema'}</button>
    {notice && <p role="status" className="settings-hint">{notice}</p>}
    {error && <p role="alert" className="form-error">{error}</p>}
  </section>
}

const sections = [
  { id: 'profile', label: 'Perfil', icon: Smile },
  { id: 'work', label: 'Instruções', icon: BookOpen },
  { id: 'tools', label: 'Ferramentas', icon: Blocks },
  { id: 'permissions', label: 'Permissões', icon: ShieldCheck },
] as const

/** Configurações do bot em quatro seções. Perfil e instruções têm Salvar; ferramentas e permissões salvam na hora. */
export function BotSettings({ bot, saving, save, close, openIntegrations, onAutonomyChange, onComputerAccessChange }: {
  bot: Bot; saving: boolean; save: (input: BotInput, id?: string) => Promise<boolean>;
  close: () => void; openIntegrations: () => void; onAutonomyChange: (level: AutonomyLevel) => void;
  onComputerAccessChange?: (enabled: boolean) => void;
}) {
  const [section, setSection] = useState<typeof sections[number]['id']>('profile')
  const [failed, setFailed] = useState(false)
  const [original] = useState<BotInput>({
    name: bot.name, focus: bot.focus, tone: bot.tone, color: bot.color, shape: bot.shape, instructions: bot.instructions,
    model_tier: bot.model_tier ?? 'auto', skills: bot.skills ?? [],
  })
  const [profile, setProfile] = useState(original)
  const dirty = JSON.stringify(profile) !== JSON.stringify(original)
  const [autonomy, setAutonomy] = useState<AutonomyLevel>(bot.autonomy ?? 'ask')
  const [autonomyBusy, setAutonomyBusy] = useState(false)
  const [autonomyError, setAutonomyError] = useState('')
  const [computerAccess, setComputerAccess] = useState(bot.computer_enabled ?? false)
  const [computerBusy, setComputerBusy] = useState(false)
  const [computerError, setComputerError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFailed(false)
    if (await save(profile, bot.id)) close()
    else setFailed(true)
  }

  function leave(next = close) {
    if (!dirty || window.confirm('Sair sem salvar as mudanças?')) next()
  }

  async function chooseAutonomy(level: AutonomyLevel) {
    const before = autonomy
    if (level === before) return
    if (level === 'full' && !window.confirm(`Deixar ${bot.name} enviar mensagens, alterar dados e publicar código sem perguntar? Pagar e apagar continuam pedindo sua confirmação. Você pode voltar atrás aqui quando quiser.`)) return
    setAutonomy(level)
    setAutonomyBusy(true)
    setAutonomyError('')
    try {
      onAutonomyChange((await api.setBotAutonomy(bot.id, level)).autonomy)
    } catch (error) {
      setAutonomy(before)
      setAutonomyError(errorMessage(error))
    } finally { setAutonomyBusy(false) }
  }

  async function chooseComputerAccess(enabled: boolean) {
    setComputerAccess(enabled)
    setComputerBusy(true)
    setComputerError('')
    try {
      const saved = await api.setBotComputerAccess(bot.id, enabled)
      setComputerAccess(saved.computer_enabled)
      onComputerAccessChange?.(saved.computer_enabled)
    } catch (error) {
      setComputerAccess(!enabled)
      setComputerError(errorMessage(error))
    }
    finally { setComputerBusy(false) }
  }

  return <dialog ref={element => { if (element && !element.open) element.showModal() }} className="settings-dialog" aria-label={`Configurações de ${bot.name}`}
    onCancel={event => { event.preventDefault(); leave() }} onMouseDown={event => { if (event.target === event.currentTarget) leave() }}>
    <form className="settings-panel" onSubmit={submit} noValidate>
      <header className="settings-head">
        <Creature shape={profile.shape} color={profile.color} size={52} />
        <div><h2>{profile.name || bot.name}</h2><p>{focuses[profile.focus].label}</p></div>
        <button type="button" className="icon-button" aria-label="Fechar" onClick={() => leave()}><X size={19} /></button>
      </header>
      <nav className="settings-tabs" aria-label="Seções das configurações">
        {sections.map(({ id, label, icon: Icon }) => <button key={id} type="button" aria-current={section === id ? 'page' : undefined} onClick={() => setSection(id)}><Icon size={16} aria-hidden="true" /> {label}</button>)}
      </nav>
      <div className="settings-body" key={section}>
        {section === 'profile' && <>
          <label className="settings-field">Nome<input value={profile.name} maxLength={48} required
            onChange={event => setProfile({ ...profile, name: event.target.value })} /></label>
          <fieldset className="settings-block"><legend>Carinha</legend>
            <LookPicker value={profile} onChange={look => setProfile({ ...profile, ...look })} />
          </fieldset>
          <fieldset className="settings-block"><legend>Trabalho</legend>
            <div className="settings-choices">{focusOptions.map(value => <label key={value} className="settings-choice">
              <input type="radio" name="focus" checked={profile.focus === value} onChange={() => setProfile({ ...profile, focus: value })} />
              <strong>{focuses[value].label}</strong><small>{focuses[value].description}</small>
            </label>)}</div>
          </fieldset>
        </>}
        {section === 'work' && <>
          <label className="settings-field">O que {profile.name || 'este bot'} faz<textarea value={profile.instructions} maxLength={4000} rows={9} required
            onChange={event => setProfile({ ...profile, instructions: event.target.value })} />
            <small>{profile.instructions.length.toLocaleString('pt-BR')} de 4.000 caracteres</small></label>
          <fieldset className="settings-block"><legend>Tom</legend>
            <div className="settings-pills">{toneOptions.map(value => <label key={value}>
              <input type="radio" name="tone" checked={profile.tone === value} onChange={() => setProfile({ ...profile, tone: value })} />{tones[value].label}</label>)}</div>
          </fieldset>
          <TierPicker value={profile.model_tier ?? 'auto'} onChange={model_tier => setProfile({ ...profile, model_tier })} />
          <SkillPicker value={profile.skills ?? []} onChange={skills => setProfile({ ...profile, skills })} />
        </>}
        {section === 'tools' && <>
          <BotToolsPanel bot={bot} openIntegrations={() => leave(openIntegrations)} />
          <BotMcpPicker botId={bot.id} botName={bot.name} />
          <SiteLogins bot={bot} />
          <BotSystemsPanel bot={bot} />
        </>}
        {section === 'permissions' && <>
          <fieldset className="settings-block"><legend>Autonomia</legend>
            <div className="settings-choices single">
              {autonomyOptions.map(level => <label key={level} className="settings-choice">
                <input type="radio" name="autonomy" checked={autonomy === level} disabled={autonomyBusy} onChange={() => void chooseAutonomy(level)} />
                <strong>{autonomyLevels[level].label}{level === 'ask' && <span className="settings-tag">Padrão</span>}</strong><small>{autonomyLevels[level].hint}</small></label>)}
            </div>
            <p className="settings-hint"><ShieldCheck size={14} aria-hidden="true" /> Em todos os níveis, pagar, apagar e mexer em arquivos ou programas do seu computador pedem confirmação.</p>
            {autonomyError && <p role="alert" className="form-error">{autonomyError}</p>}
          </fieldset>
          <section className="settings-block"><h3>Seu computador</h3>
            <ul className="settings-list"><li><label className="plugin-switch-row">
              <span className="settings-row-text"><strong>Usar o meu computador</strong><small>Vem desligado. Ligado, este bot usa o navegador, as pastas liberadas e os programas do seu computador, com as suas contas já abertas. O que ele ler passa pela IA na nuvem. Ligue só se o trabalho precisar.</small></span>
              <input type="checkbox" className="plugin-switch" checked={computerAccess} disabled={computerBusy} onChange={event => void chooseComputerAccess(event.target.checked)} />
            </label></li></ul>
            {computerError && <p role="alert" className="form-error">{computerError}</p>}
          </section>
        </>}
        {(section === 'tools' || section === 'permissions') && <p className="settings-hint">As mudanças desta seção são salvas na hora e valem só para {bot.name}.</p>}
      </div>
      {dirty && <footer className="settings-foot">
        <span role="status">{failed ? 'Não salvou. Confira os campos e tente de novo.' : 'Mudanças não salvas'}</span>
        <button className="text-button" type="button" disabled={saving} onClick={() => { setProfile(original); setFailed(false) }}>Descartar</button>
        <button className="primary" disabled={saving || !profile.name.trim() || !profile.instructions.trim()}><Check size={17} /> {saving ? 'Salvando…' : 'Salvar'}</button>
      </footer>}
    </form>
  </dialog>
}
