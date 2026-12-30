import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { ArrowLeft, ArrowRight, Check, Egg as EggIcon, Globe, MessageCircle, X } from 'lucide-react'
import type { Bot, BotInput, User } from './api'
import { AgendaApps } from './AgendaApps'
import { BrowserPanel, useBrowserStatus } from './BrowserPanel'
import { colorOptions, colors, emptyProfile, focusOptions, focuses, nameIdeas, shapeOptions, shapes, toneOptions, tones } from './catalog'
import { Creature, Egg } from './Egg'
import { todayApi } from './todayApi'
import { WhatsAppPrep } from './WhatsAppPrep'
import type { EggState } from './Egg'

const steps = ['name', 'focus', 'tone', 'hatch', 'look', 'connect'] as const
type Step = 'intro' | typeof steps[number]

function Progress({ step }: { step: Step }) {
  const index = steps.findIndex(item => item === step)
  return <ol className="hatch-progress" aria-label={`Etapa ${index + 1} de ${steps.length}`}>
    {steps.map((item, position) => <li key={item} className={position <= index ? 'done' : ''} />)}
  </ol>
}

export function LookPicker({ value, onChange }: {
  value: Pick<BotInput, 'shape' | 'color'>; onChange: (look: Pick<BotInput, 'shape' | 'color'>) => void
}) {
  return <div className="look-picker">
    <div className="look-group" role="group" aria-label="Formato">
      {shapeOptions.map(shape => <button key={shape} type="button" className="look-shape" aria-pressed={value.shape === shape}
        title={shapes[shape]} aria-label={shapes[shape]} onClick={() => onChange({ ...value, shape })}>
        <Creature shape={shape} color={value.color} size={40} />
      </button>)}
    </div>
    <div className="look-group" role="group" aria-label="Cor">
      {colorOptions.map(color => <button key={color} type="button" aria-pressed={value.color === color}
        aria-label={colors[color].label} title={colors[color].label} className="swatch" style={{ color: colors[color].hex }}
        onClick={() => onChange({ ...value, color })}><span /></button>)}
    </div>
  </div>
}

const shops = ['nuvemshop', 'mercadolivre']

export function ConnectApps({ bot, shop = true }: { bot: Bot; shop?: boolean }) {
  const { status } = useBrowserStatus(bot.id)
  const [open, setOpen] = useState<string | null>(null)
  const [preparing, setPreparing] = useState(false)
  // Aqui ainda não há conversa na tela: o cartão de login espera a pessoa lá.
  const [waiting, setWaiting] = useState(false)
  const askedLogin = useCallback(() => { setOpen(null); setWaiting(true) }, [])
  return <>
    <div className="hatch-apps">
      {(status?.apps ?? []).filter(app => shop || !shops.includes(app.id)).map(app => <button key={app.id} type="button" className={`hatch-app ${app.connected ? 'connected' : ''}`} onClick={() => app.id === 'whatsapp' && !app.connected ? setPreparing(true) : setOpen(app.id)}>
        <strong>{app.name}</strong>
        <small>{app.connected ? <><Check size={13} /> Conectado</> : 'Entrar'}</small>
      </button>)}
      <button type="button" className="hatch-app" onClick={() => setOpen('')}>
        <strong><Globe size={15} /> Outro site</strong><small>Abrir navegador</small>
      </button>
    </div>
    {status && !status.available && <p className="hatch-hint">O navegador dos bots está fora do ar. Você pode conectar depois.</p>}
    {waiting && <p className="hatch-hint" role="status">O site pediu login. Deixei os campos na conversa com {bot.name}: termine aqui e preencha lá.</p>}
    {preparing && <WhatsAppPrep name={bot.name} onClose={() => setPreparing(false)} onOpen={() => {
      setPreparing(false)
      setOpen('whatsapp')
      // Começa a acompanhar: assim que conectar, o app mostra aqui e em Hoje.
      void todayApi.follow(bot.id).catch(() => undefined)
    }} />}
    {open !== null && <BrowserPanel bot={bot} initialApp={open || undefined} onLogin={askedLogin} onClose={() => setOpen(null)} />}
  </>
}

export function Hatch({ user, first, save, onFinish, onCancel }: {
  user: User
  first: boolean
  save: (input: BotInput, id?: string) => Promise<Bot | null>
  onFinish: (bot: Bot | null) => void
  onCancel: () => void
}) {
  const [step, setStep] = useState<Step>(first ? 'intro' : 'name')
  const [profile, setProfile] = useState<BotInput>(emptyProfile)
  const [edited, setEdited] = useState(false)
  const [egg, setEgg] = useState<EggState>('idle')
  const [bot, setBot] = useState<Bot | null>(null)
  const [busy, setBusy] = useState(false)
  const timer = useRef<number | undefined>(undefined)
  const nameInput = useRef<HTMLInputElement>(null)
  const jobInput = useRef<HTMLTextAreaElement>(null)

  useEffect(() => () => window.clearTimeout(timer.current), [])
  useEffect(() => { if (step === 'name') nameInput.current?.focus() }, [step])

  const name = profile.name.trim()
  const index = steps.findIndex(item => item === step)
  const back = () => index > 0 ? setStep(steps[index - 1]) : first ? setStep('intro') : onCancel()
  const next = () => setStep(steps[index + 1] ?? 'connect')

  function setFocus(focus: BotInput['focus']) {
    setProfile(current => ({ ...current, focus, instructions: edited && current.instructions.trim() ? current.instructions : focuses[focus].template }))
    if (focus === 'custom') window.setTimeout(() => jobInput.current?.focus())
  }

  async function hatch() {
    if (busy) return
    setBusy(true)
    setEgg('cracking')
    const [created] = await Promise.all([save(profile), new Promise(resolve => { timer.current = window.setTimeout(resolve, 1100) })])
    setBusy(false)
    if (!created) {
      setEgg('wobble')
      return
    }
    setBot(created)
    setEgg('hatched')
    timer.current = window.setTimeout(() => setStep('look'), 1700)
  }

  async function saveLook() {
    if (!bot) return
    if (bot.shape === profile.shape && bot.color === profile.color) {
      setStep('connect')
      return
    }
    setBusy(true)
    const updated = await save(profile, bot.id)
    setBusy(false)
    if (updated) {
      setBot(updated)
      setStep('connect')
    }
  }

  function submitName(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (name) next()
  }

  const locked = step === 'hatch' || step === 'look' || step === 'connect'
  const eggState: EggState = step === 'hatch' && egg === 'idle' ? 'wobble' : egg
  return <div className="hatch-shell">
    <header className="hatch-top">
      {step !== 'intro' && !locked ? <button className="icon-button" onClick={back} aria-label="Voltar"><ArrowLeft size={18} /></button> : <span />}
      {step !== 'intro' ? <Progress step={step} /> : <span />}
      {!bot ? <button className="text-button" onClick={onCancel} disabled={busy}>{first ? 'Pular por agora' : <><X size={16} /> Cancelar</>}</button> : <span />}
    </header>

    <div className="hatch-body">
      <div className="hatch-visual">
        {step === 'look' || step === 'connect'
          ? <div className="creature-stage"><Creature shape={profile.shape} color={profile.color} size={190} className="bounce" /></div>
          : <Egg color={profile.color} shape={profile.shape} state={eggState} />}
        {name && step !== 'intro' && <div className="egg-tag">{name}{step !== 'name' && <small> · {focuses[profile.focus].label} · {tones[profile.tone].label}</small>}</div>}
      </div>

      <div className="hatch-panel" key={step}>
        {step === 'intro' && <>
          <span className="hatch-kicker"><EggIcon size={14} /> Hatch</span>
          <h1>{user.name}, vamos chocar seu primeiro bot.</h1>
          <p>Seus bots são a sua equipe: você conversa direto com cada um. Dê um nome, um papel e um jeito de falar. Quando o ovo rachar, você escolhe a aparência e conecta os apps que o bot vai usar no navegador exclusivo dele.</p>
          <div className="hatch-actions"><button className="primary" onClick={() => setStep('name')}>Começar <ArrowRight size={16} /></button></div>
        </>}

        {step === 'name' && <form onSubmit={submitName}>
          <h1>Como o bot vai se chamar?</h1>
          <p>É o nome que aparece na sua lista de bots.</p>
          <input ref={nameInput} className="hatch-input" value={profile.name} maxLength={48} placeholder="Nome do bot"
            onChange={event => setProfile({ ...profile, name: event.target.value })} />
          <div className="hatch-chips">{nameIdeas.map(idea => <button type="button" key={idea} className="secondary" onClick={() => setProfile({ ...profile, name: idea })}>{idea}</button>)}</div>
          <div className="hatch-actions"><button className="primary" disabled={!name}>Continuar <ArrowRight size={16} /></button></div>
        </form>}

        {step === 'focus' && <>
          <h1>Qual o trabalho de {name}?</h1>
          <p>Escolha um ponto de partida e ajuste do seu jeito. Quando o trabalho aumentar, crie outro.</p>
          <div className="hatch-options grid">{focusOptions.map(focus => <button key={focus} type="button" aria-pressed={profile.focus === focus}
            className="hatch-option" onClick={() => setFocus(focus)}>
            <strong>{focuses[focus].label}</strong><span>{focuses[focus].description}</span>
          </button>)}</div>
          <label className="hatch-label">O que {name} vai fazer
            <textarea ref={jobInput} value={profile.instructions} rows={4} maxLength={1500}
              placeholder="Ex.: Todo dia às 9h, leia o WhatsApp, separe quem pediu orçamento e rascunhe as respostas para eu aprovar."
              onChange={event => { setEdited(true); setProfile({ ...profile, instructions: event.target.value }) }} />
            <small>Escreva como se estivesse explicando para alguém novo na equipe. Dá para mudar depois.</small>
          </label>
          <div className="hatch-actions"><button className="primary" disabled={!profile.instructions.trim()} onClick={next}>Continuar <ArrowRight size={16} /></button></div>
        </>}

        {step === 'tone' && <>
          <h1>E o jeito de {name}?</h1>
          <p>É assim que {name} vai falar com você.</p>
          <div className="hatch-options two">{toneOptions.map(tone => <button key={tone} type="button" aria-pressed={profile.tone === tone}
            className="hatch-option" onClick={() => setProfile({ ...profile, tone })}>
            <strong>{tones[tone].label}</strong><span>“{tones[tone].sample}”</span>
          </button>)}</div>
          <div className="hatch-actions"><button className="primary" onClick={next}>Tudo pronto <ArrowRight size={16} /></button></div>
        </>}

        {step === 'hatch' && <>
          <h1>{egg === 'hatched' ? `${bot?.name ?? name} nasceu!` : `${name} está pronto para nascer.`}</h1>
          <p>{egg === 'hatched' ? 'Agora escolha a aparência.' : 'Clique para rachar o ovo.'}</p>
          {egg !== 'hatched' && <div className="hatch-actions">
            <button className="primary hatch-cta" disabled={busy} onClick={() => void hatch()}><EggIcon size={17} /> {busy ? 'Rachando…' : 'Chocar o ovo'}</button>
            <button className="text-button" disabled={busy} onClick={back}>Revisar</button>
          </div>}
        </>}

        {step === 'look' && <>
          <h1>Dê uma cara para {bot?.name ?? name}.</h1>
          <p>Escolha o formato e a cor. Dá para trocar quando quiser nas configurações do bot.</p>
          <LookPicker value={profile} onChange={look => setProfile({ ...profile, ...look })} />
          <div className="hatch-actions"><button className="primary" disabled={busy} onClick={() => void saveLook()}>{busy ? 'Salvando…' : 'Ficou ótimo'} <ArrowRight size={16} /></button></div>
        </>}

        {step === 'connect' && bot && <>
          <h1>Conecte {bot.name} aos seus apps.</h1>
          <p>Cada bot tem o próprio navegador. Entre uma vez nas contas que {bot.name} vai usar: os logins ficam lá, separados de você e dos outros bots.</p>
          <ConnectApps bot={bot} />
          {bot.focus === 'schedule' && <AgendaApps />}
          <div className="hatch-actions">
            <button className="primary" onClick={() => onFinish(bot)}><MessageCircle size={16} /> Conversar com {bot.name}</button>
            <button className="text-button" onClick={() => onFinish(bot)}>Conectar depois</button>
          </div>
        </>}
      </div>
    </div>
  </div>
}
