import { Check, Globe, X } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import type { Bot, BotInput } from './api'
import { useBrowserStatus } from './BrowserPanel'
import { focusOptions, focuses, toneOptions, tones } from './catalog'
import { Creature } from './Egg'
import { LookPicker } from './Hatch'

/** Painel lateral com as configurações do bot: carinha, papel, tom, instruções e apps. */
export function BotSettings({ bot, saving, save, close, browse }: {
  bot: Bot; saving: boolean; save: (input: BotInput, id?: string) => Promise<boolean>; close: () => void; browse: () => void;
}) {
  const [profile, setProfile] = useState<BotInput>({
    name: bot.name, focus: bot.focus, tone: bot.tone, color: bot.color, shape: bot.shape, instructions: bot.instructions,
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
        <div className="drawer-section">
          <span className="drawer-label">Computador do bot</span>
          <p className="drawer-apps"><Globe size={14} /> {connected.length ? connected.map(app => app.name).join(', ') : 'Nenhum app conectado ainda'}</p>
          <button className="secondary" type="button" onClick={browse}><Globe size={15} /> Abrir navegador de {bot.name}</button>
        </div>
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
