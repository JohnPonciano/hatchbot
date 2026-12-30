import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent, KeyboardEvent, MouseEvent } from 'react'
import { ArrowLeft, ArrowRight, Check, ClipboardCopy, Globe, Hand, Keyboard, LockKeyhole, MessageSquareReply, MousePointerClick, Play, Plus, QrCode, RotateCw, ShieldAlert, Sparkles, Square, Trash2, X } from 'lucide-react'
import { api, browserStreamUrl, errorMessage } from './api'
import type { Bot, BrowserStatus, ReplyDraft } from './api'
import { BotAvatar } from './Egg'
import { TypeBar, readForm } from './BrowserType'
import type { PageForm } from './BrowserType'
import { siteLogins } from './siteLogins'
import { todayApi } from './todayApi'

const WIDTH = 1280
const HEIGHT = 800
const MODIFIER_KEYS = new Set(['Control', 'Shift', 'Alt', 'Meta', 'CapsLock', 'Dead'])
const BUTTONS = ['left', 'middle', 'right'] as const

type Link = 'connecting' | 'live' | 'closed'
type Tab = { id: number; title: string; url: string; active: boolean }
/** O bot usando este navegador sozinho (modo agente). paused = a pessoa assumiu o controle. */
type Agent = { name: string; goal: string; step: string; paused: boolean }
type Incoming =
  | { type: 'frame'; data: string }
  | { type: 'state'; url: string; tabs: Tab[]; agent: Agent | null }
  | { type: 'form'; form: PageForm }
  | { type: 'error'; message: string }

function isTab(value: unknown): value is Tab {
  return typeof value === 'object' && value !== null
    && 'id' in value && typeof value.id === 'number'
    && 'title' in value && typeof value.title === 'string'
    && 'url' in value && typeof value.url === 'string'
    && 'active' in value && typeof value.active === 'boolean'
}

function tabLabel(tab: Tab) {
  if (tab.title) return tab.title
  if (!tab.url || tab.url === 'about:blank') return 'Nova aba'
  try { return new URL(tab.url).hostname } catch { return tab.url }
}

/** Título das páginas de recusa da Akamai e da Cloudflare, que barram navegadores de servidor. */
const REFUSED = /^(access denied|attention required! \| cloudflare)$/i

/** Apps de mensagem: o bot escreve, mas quem envia é sempre a pessoa. */
const MESSAGING = ['whatsapp.com', 'instagram.com', 'messenger.com', 'facebook.com', 'telegram.org']

export function isMessagingApp(url: string) {
  try {
    const host = new URL(url).hostname
    return MESSAGING.some(domain => host === domain || host.endsWith('.' + domain))
  } catch {
    return false
  }
}

/** Copiloto "Como respondo?": lê a conversa aberta e rascunha a resposta para a pessoa enviar. */
function Copilot({ bot, messaging, paste, close }: {
  bot: Bot; messaging: boolean; paste: (text: string) => void; close: () => void;
}) {
  const [note, setNote] = useState('')
  const [draft, setDraft] = useState<ReplyDraft | null>(null)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')

  async function suggest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setMessage('')
    try {
      const result = await api.suggestReply(bot.id, note.trim())
      setDraft(result)
      setText(result.draft)
    } catch (failure) {
      setMessage(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setMessage('Copiado. Cole na conversa e envie quando quiser.')
    } catch {
      setMessage('Não consegui copiar. Selecione o texto e copie com Ctrl+C.')
    }
  }

  return <aside className="copilot" aria-label="Como respondo?">
    <header><strong><MessageSquareReply size={16} /> Como respondo?</strong>
      <button className="icon-button" aria-label="Fechar copiloto" onClick={close}><X size={16} /></button></header>
    <p className="copilot-hint">Abra a conversa no navegador e {bot.name} sugere a resposta. {messaging
      ? 'Em apps de mensagem quem envia é sempre você: o bot nunca aperta Enviar.'
      : 'Você confere antes de usar.'}</p>
    <form onSubmit={suggest}>
      <label>O que você quer dizer? <small>(opcional)</small>
        <textarea rows={2} maxLength={500} value={note} placeholder="Ex.: abrimos sábado das 9h às 13h"
          onChange={event => setNote(event.target.value)} /></label>
      <button className="primary" disabled={busy}><Sparkles size={15} /> {busy ? 'Lendo a conversa…' : draft ? 'Sugerir de novo' : 'Sugerir resposta'}</button>
    </form>
    {draft && <div className="copilot-result">
      {draft.summary && <p className="copilot-summary">{draft.summary}</p>}
      <label>Resposta sugerida{draft.econ && <span className="econ-badge">Modo econômico</span>}
        <textarea rows={6} value={text} onChange={event => setText(event.target.value)} /></label>
      <div className="copilot-actions">
        <button className="secondary" type="button" onClick={() => void copy()}><ClipboardCopy size={15} /> Copiar</button>
        <button className="secondary" type="button" disabled={!text.trim()} onClick={() => {
          paste(text)
          setMessage('Escrevi no campo selecionado. Confira e envie você mesmo.')
        }}><MessageSquareReply size={15} /> Escrever no campo</button>
      </div>
      <small className="copilot-tip">Para escrever no campo, clique antes na caixa de mensagem da conversa.</small>
    </div>}
    {message && <p className="copilot-message" role="status">{message}</p>}
  </aside>
}

const hostOf = (url: string) => { try { return new URL(url).hostname } catch { return '' } }

function readAgent(value: unknown): Agent | null {
  if (typeof value !== 'object' || value === null) return null
  const text = (key: string) => key in value && typeof (value as Record<string, unknown>)[key] === 'string' ? String((value as Record<string, unknown>)[key]) : ''
  return { name: text('name') || 'Bot', goal: text('goal'), step: text('step'), paused: 'paused' in value && value.paused === true }
}

function parse(raw: unknown): Incoming | null {
  if (typeof raw !== 'string') return null
  try {
    const value: unknown = JSON.parse(raw)
    if (typeof value !== 'object' || value === null || !('type' in value)) return null
    if (value.type === 'frame' && 'data' in value && typeof value.data === 'string') return { type: 'frame', data: value.data }
    if (value.type === 'state' && 'url' in value && typeof value.url === 'string') {
      return {
        type: 'state', url: value.url,
        tabs: 'tabs' in value && Array.isArray(value.tabs) ? value.tabs.filter(isTab) : [],
        agent: 'agent' in value ? readAgent(value.agent) : null,
      }
    }
    if (value.type === 'form') return { type: 'form', form: readForm(value) }
    if (value.type === 'error' && 'message' in value && typeof value.message === 'string') return { type: 'error', message: value.message }
  } catch {
    return null
  }
  return null
}

export function useBrowserStatus(botId: string, active = true) {
  const [status, setStatus] = useState<BrowserStatus | null>(null)
  const [error, setError] = useState('')
  const refresh = useCallback(async (signal?: AbortSignal) => {
    try {
      const next = await api.browser(botId, signal)
      if (!signal?.aborted) { setStatus(next); setError('') }
    } catch (failure) {
      if (!signal?.aborted) setError(errorMessage(failure))
    }
  }, [botId])
  useEffect(() => {
    if (!active) return
    const controller = new AbortController()
    const load = () => api.browser(botId, controller.signal)
      .then(next => { setStatus(next); setError('') })
      .catch((failure: unknown) => { if (!controller.signal.aborted) setError(errorMessage(failure)) })
    void load()
    const timer = window.setInterval(() => void load(), 5000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [active, botId])
  return { status, error, refresh }
}

export function BrowserPanel({ bot, initialApp, takeOver, onLogin, onClose }: {
  bot: Bot; initialApp?: string; takeOver?: boolean; onLogin: (botId: string) => void; onClose: () => void
}) {
  const [agent, setAgent] = useState<Agent | null>(null)
  const tookOver = useRef(false)
  const [frame, setFrame] = useState<string | null>(null)
  const [url, setUrl] = useState('')
  const [tabs, setTabs] = useState<Tab[]>([])
  const [address, setAddress] = useState('')
  const [editing, setEditing] = useState(false)
  const [link, setLink] = useState<Link>('connecting')
  const [notice, setNotice] = useState('')
  const [copilot, setCopilot] = useState(false)
  const [form, setForm] = useState<PageForm>({ site: null, field: null })
  // No celular, tocar num campo da página não abre o teclado: a barra de digitação faz isso.
  const [touch] = useState(() => window.matchMedia('(pointer: coarse)').matches)
  const [typing, setTyping] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [resetting, setResetting] = useState(false)
  const socket = useRef<WebSocket | null>(null)
  const screen = useRef<HTMLDivElement>(null)
  const image = useRef<HTMLImageElement>(null)
  const lastMove = useRef(0)
  // Página em que o navegador estava quando pedimos outro app: a imagem dela não deve aparecer.
  const [leaving, setLeaving] = useState<string | null>(null)
  const greeted = useRef(false)
  const pageUrl = useRef('')
  const asked = useRef(false)
  const [confirming, setConfirming] = useState(false)
  const { status, error: statusError, refresh } = useBrowserStatus(bot.id)
  const startApp = attempt === 0 ? initialApp : undefined

  useEffect(() => {
    let retry: number | undefined
    const ws = new WebSocket(browserStreamUrl(bot.id, startApp))
    socket.current = ws
    greeted.current = false
    ws.onopen = () => { setLink('live'); setNotice('') }
    ws.onmessage = event => {
      const message = parse(event.data)
      if (!message) return
      if (message.type === 'frame') setFrame(`data:image/jpeg;base64,${message.data}`)
      else if (message.type === 'state') {
        const first = !greeted.current
        greeted.current = true
        setLeaving(current => first ? (startApp ? message.url : null) : current === message.url ? current : null)
        pageUrl.current = message.url
        setUrl(message.url); setTabs(message.tabs); setAgent(message.agent)
        // Veio do botão "Assumir controle" do chat: pausa o bot assim que a tela abre.
        if (takeOver && !tookOver.current && message.agent && !message.agent.paused) {
          tookOver.current = true
          ws.send(JSON.stringify({ type: 'agent_pause' }))
        }
      }
      else if (message.type === 'form') {
        setForm(message.form)
        // Login se preenche no chat, com campos de verdade. Quem veio de lá para entrar pelo site fica na página.
        if (message.form.site && !takeOver && !asked.current) {
          asked.current = true
          siteLogins.ask(bot.id, pageUrl.current).then(() => onLogin(bot.id)).catch(failure => setNotice(errorMessage(failure)))
        }
      }
      else { setNotice(message.message); setLeaving(null) }
    }
    ws.onclose = event => {
      setLink('closed')
      if (event.reason) setNotice(event.reason)
      if (event.code === 1012) {
        setFrame(null); setAgent(null); setTabs([])
        retry = window.setTimeout(() => {
          setLink('connecting')
          setAttempt(value => value + 1)
        }, 250)
      }
    }
    return () => { window.clearTimeout(retry); ws.onclose = null; ws.close() }
  }, [bot.id, startApp, attempt, takeOver, onLogin])

  const currentUrl = url === 'about:blank' ? '' : url
  const driving = !!agent && !agent.paused
  const target = startApp ? status?.apps.find(app => app.id === startApp) : undefined
  const arriving = leaving !== null && !!startApp && (!target || hostOf(leaving) !== hostOf(target.url))
  const pairing = !agent && !arriving && hostOf(currentUrl) === 'web.whatsapp.com' && !!status && !status.apps.some(app => app.id === 'whatsapp' && app.connected)
  const refused = tabs.some(tab => tab.active && REFUSED.test(tab.title.trim()))

  const send = useCallback((event: object) => {
    const ws = socket.current
    if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify(event))
  }, [])

  const point = useCallback((clientX: number, clientY: number) => {
    const box = image.current?.getBoundingClientRect()
    if (!box || box.width === 0) return { x: 0, y: 0 }
    return {
      x: Math.round((clientX - box.left) / box.width * WIDTH),
      y: Math.round((clientY - box.top) / box.height * HEIGHT),
    }
  }, [])

  useEffect(() => {
    const element = screen.current
    if (!element) return
    function onWheel(event: WheelEvent) {
      event.preventDefault()
      if (element?.dataset.driving === 'true') return
      send({ type: 'wheel', ...point(event.clientX, event.clientY), dx: event.deltaX, dy: event.deltaY })
    }
    element.addEventListener('wheel', onWheel, { passive: false })
    return () => element.removeEventListener('wheel', onWheel)
  }, [send, point])

  function mouse(action: 'down' | 'up' | 'move', event: MouseEvent<HTMLDivElement>) {
    if (driving) return
    if (action === 'move') {
      const now = performance.now()
      if (event.buttons === 0 && now - lastMove.current < 60) return
      lastMove.current = now
    }
    if (action === 'down') screen.current?.focus()
    send({ type: 'mouse', action, ...point(event.clientX, event.clientY), button: BUTTONS[event.button] ?? 'left', clicks: Math.max(1, event.detail) })
  }

  function key(event: KeyboardEvent<HTMLDivElement>) {
    if (driving) return
    if (MODIFIER_KEYS.has(event.key)) return
    const command = event.ctrlKey || event.metaKey
    if (command && event.key.toLowerCase() === 'v') return
    event.preventDefault()
    if (event.key.length === 1 && !command && !event.altKey) {
      send({ type: 'text', text: event.key })
      return
    }
    const parts = [event.ctrlKey && 'Control', event.altKey && 'Alt', event.metaKey && 'Meta', event.shiftKey && event.key.length > 1 && 'Shift']
      .filter((part): part is string => typeof part === 'string')
    send({ type: 'key', key: [...parts, event.key === ' ' ? 'Space' : event.key].join('+') })
  }

  function go(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setEditing(false)
    if (address.trim()) send({ type: 'navigate', url: address })
  }

  async function reset() {
    if (!window.confirm(`Apagar todos os logins e cookies do navegador de ${bot.name}?`)) return
    setResetting(true)
    try {
      await api.resetBrowser(bot.id)
      setFrame(null)
      setLink('connecting')
      setAttempt(value => value + 1)
      await refresh()
    } catch (failure) {
      setNotice(errorMessage(failure))
    } finally {
      setResetting(false)
    }
  }

  async function confirmPairing() {
    setConfirming(true)
    try {
      await todayApi.confirmWhatsApp(bot.id)
    } catch (failure) {
      setConfirming(false)
      setNotice(errorMessage(failure))
    }
  }

  const connected = status?.apps.filter(app => app.connected).length ?? 0
  return <div className="browser-overlay" role="dialog" aria-modal="true" aria-label={`Navegador de ${bot.name}`}>
    <div className={`browser-window ${driving ? 'agent-driving' : agent ? 'agent-paused' : ''}`}>
      <header className="browser-header">
        <div className="browser-title"><BotAvatar name={bot.name} color={bot.color} /><div><strong>Navegador de {bot.name}</strong><small><LockKeyhole size={12} /> Perfil exclusivo · {connected} {connected === 1 ? 'app conectado' : 'apps conectados'}</small></div></div>
        <div className="browser-nav">
          <button className="icon-button" title="Voltar" aria-label="Voltar" onClick={() => send({ type: 'back' })}><ArrowLeft size={17} /></button>
          <button className="icon-button" title="Avançar" aria-label="Avançar" onClick={() => send({ type: 'forward' })}><ArrowRight size={17} /></button>
          <button className="icon-button" title="Recarregar" aria-label="Recarregar" onClick={() => send({ type: 'reload' })}><RotateCw size={16} /></button>
          <form className="address" onSubmit={go}>
            <Globe size={15} />
            <input aria-label="Endereço" value={editing ? address : currentUrl} placeholder="Digite um endereço ou pesquise"
              onFocus={() => { setAddress(currentUrl); setEditing(true) }} onBlur={() => setEditing(false)} onChange={event => setAddress(event.target.value)} />
          </form>
        </div>
        <button className="icon-button" title="Fechar" aria-label="Fechar navegador" onClick={onClose}><X size={19} /></button>
      </header>
      <div className="browser-tabs" role="tablist" aria-label="Abas">
        {tabs.map(tab => <div key={tab.id} className={`browser-tab ${tab.active ? 'active' : ''}`}>
          <button role="tab" aria-selected={tab.active} title={tab.url} onClick={() => send({ type: 'switch_tab', id: tab.id })}>
            {tabLabel(tab)}
          </button>
          <button className="tab-close" title="Fechar aba" aria-label={`Fechar aba ${tabLabel(tab)}`} onClick={() => send({ type: 'close_tab', id: tab.id })}><X size={13} /></button>
        </div>)}
        <button className="icon-button tab-new" title="Nova aba" aria-label="Nova aba" onClick={() => send({ type: 'new_tab' })}><Plus size={16} /></button>
      </div>
      <div className="browser-apps" aria-label="Apps">
        <button className={`copilot-toggle ${copilot ? 'active' : ''}`} aria-pressed={copilot} disabled={driving}
          title="O bot lê a conversa aberta e sugere a resposta" onClick={() => setCopilot(value => !value)}>
          <MessageSquareReply size={15} /> Como respondo?
        </button>
        {(status?.apps ?? []).map(app => <button key={app.id} className={`app-chip ${app.connected ? 'connected' : ''}`}
          title="Clique para abrir aqui; Ctrl+clique abre em nova aba"
          onClick={event => send({ type: event.ctrlKey || event.metaKey ? 'new_tab' : 'navigate', url: app.url })}>
          <span className="app-dot" />{app.name}{app.connected && <small>conectado</small>}
        </button>)}
        {status && !status.available && <span className="browser-warning">Serviço de navegador fora do ar</span>}
        {statusError && <span className="browser-warning">{statusError}</span>}
      </div>
      {agent && <div className={`agent-banner ${driving ? 'driving' : 'paused'}`} role="status">
        {driving ? <MousePointerClick size={17} /> : <Hand size={17} />}
        <div>
          <strong>{driving ? `${agent.name} está usando o navegador` : 'Você está no controle'}</strong>
          <small>{driving ? agent.step || agent.goal : `${agent.name} espera você terminar para continuar: ${agent.goal}`}</small>
        </div>
        <div className="agent-banner-actions">
          {driving
            ? <button className="take-control" onClick={() => send({ type: 'agent_pause' })}><Hand size={15} /> Assumir controle</button>
            : <button className="take-control" onClick={() => send({ type: 'agent_resume' })}><Play size={15} /> Devolver para {agent.name}</button>}
          <button className="secondary" onClick={() => send({ type: 'agent_stop' })}><Square size={13} /> Parar</button>
        </div>
      </div>}
      {refused && <div className="agent-banner paused refused" role="status">
        <ShieldAlert size={17} />
        <div><strong>Este site bloqueia navegadores que rodam em servidor</strong>
          <small>Abra o app ZaiZai no seu computador: {bot.name} passa a usar o navegador do seu PC, que o site costuma aceitar. Confira em Configurações → Permissões se “Usar o meu computador” está ligado.</small></div>
      </div>}
      {pairing && <div className="agent-banner paused refused" role="status">
        <QrCode size={17} />
        <div><strong>{confirming ? 'Conferindo a conexão…' : 'No celular: WhatsApp → Aparelhos conectados → Conectar aparelho'}</strong>
          <small>{confirming ? 'Este aviso some quando o WhatsApp responder. Você já pode fechar: o resultado aparece em Hoje.'
            : 'Aponte a câmera para o código. Ele pode levar até 1 minuto para aparecer, e a tela fica branca enquanto isso.'}</small></div>
        <div className="agent-banner-actions">
          {!confirming && <button className="secondary" onClick={() => void confirmPairing()}><Check size={14} /> Já li o código</button>}
          {!confirming && <button className="secondary" onClick={onClose}>Deixar para depois</button>}
          <button className="secondary" onClick={() => send({ type: 'reload' })}><RotateCw size={14} /> Recarregar</button>
        </div>
      </div>}
      {!driving && link === 'live' && (typing || touch && form.field) && <TypeBar field={form.field} send={send} />}
      <div className="browser-screen" ref={screen} tabIndex={0} data-driving={driving}
        onMouseDown={event => mouse('down', event)} onMouseUp={event => mouse('up', event)} onMouseMove={event => mouse('move', event)}
        onContextMenu={event => event.preventDefault()} onKeyDown={key}
        onPaste={event => { const text = event.clipboardData.getData('text'); if (text) send({ type: 'text', text }) }}>
        {frame && !arriving ? <img ref={image} src={frame} alt={`Tela do navegador de ${bot.name}`} draggable={false} />
          : <div className="browser-placeholder">
            {link === 'closed' ? 'Navegador desconectado.' : <div className="browser-loading" role="status">
              <strong>Abrindo {target?.name ?? `o navegador de ${bot.name}`}…</strong><span className="browser-progress" aria-hidden />
              <small>Costuma levar alguns segundos.</small>
              <button className="secondary browser-late" onClick={() => { setLeaving(null); setLink('connecting'); setAttempt(value => value + 1) }}><RotateCw size={14} /> Está demorando. Tentar de novo</button>
            </div>}
          </div>}
        {driving && <div className="agent-veil" onClick={() => setNotice(`Clique em Assumir controle para usar o navegador enquanto ${agent?.name ?? 'o bot'} trabalha.`)} />}
        {link !== 'live' && frame && <div className="browser-veil">{link === 'closed' ? 'Desconectado' : 'Reconectando…'}</div>}
      </div>
      {copilot && !driving && <Copilot bot={bot} messaging={isMessagingApp(currentUrl)} close={() => setCopilot(false)}
        paste={text => send({ type: 'text', text })} />}
      <footer className="browser-footer">
        <span>{notice || (driving ? `Você está só assistindo. Clique em Assumir controle para mexer enquanto ${agent?.name ?? 'o bot'} trabalha.` : touch ? 'Toque num campo da página para escrever. Os logins ficam salvos só no navegador deste bot.' : 'Clique na tela para digitar. Os logins ficam salvos só no navegador deste bot.')}</span>
        <div>
          {touch && !driving && <button className="secondary" aria-pressed={typing} onClick={() => setTyping(value => !value)}><Keyboard size={15} /> Teclado</button>}
          {link === 'closed' && <button className="secondary" onClick={() => { setLink('connecting'); setAttempt(value => value + 1) }}><RotateCw size={15} /> Reconectar</button>}
          <button className="text-button" disabled={resetting} onClick={() => void reset()}><Trash2 size={15} /> {resetting ? 'Limpando…' : 'Limpar logins'}</button>
        </div>
      </footer>
    </div>
  </div>
}
