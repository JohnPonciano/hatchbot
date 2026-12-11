import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent, KeyboardEvent, MouseEvent } from 'react'
import { ArrowLeft, ArrowRight, Globe, LockKeyhole, Plus, RotateCw, Trash2, X } from 'lucide-react'
import { api, browserPrimaryStreamUrl, browserStreamUrl, errorMessage } from './api'
import type { Bot, BrowserStatus } from './api'
import { BotAvatar } from './Egg'

const WIDTH = 1280
const HEIGHT = 800
const MODIFIER_KEYS = new Set(['Control', 'Shift', 'Alt', 'Meta', 'CapsLock', 'Dead'])
const BUTTONS = ['left', 'middle', 'right'] as const

type Link = 'connecting' | 'live' | 'closed'
type Tab = { id: number; title: string; url: string; active: boolean }
type Incoming =
  | { type: 'frame'; data: string }
  | { type: 'state'; url: string; tabs: Tab[] }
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

function parse(raw: unknown): Incoming | null {
  if (typeof raw !== 'string') return null
  try {
    const value: unknown = JSON.parse(raw)
    if (typeof value !== 'object' || value === null || !('type' in value)) return null
    if (value.type === 'frame' && 'data' in value && typeof value.data === 'string') return { type: 'frame', data: value.data }
    if (value.type === 'state' && 'url' in value && typeof value.url === 'string') {
      return { type: 'state', url: value.url, tabs: 'tabs' in value && Array.isArray(value.tabs) ? value.tabs.filter(isTab) : [] }
    }
    if (value.type === 'error' && 'message' in value && typeof value.message === 'string') return { type: 'error', message: value.message }
  } catch {
    return null
  }
  return null
}

export function useBrowserStatus(botId: string, active = true, primary = false) {
  const [status, setStatus] = useState<BrowserStatus | null>(null)
  const [error, setError] = useState('')
  const load = useCallback((signal?: AbortSignal) =>
    primary ? api.browserPrimary(signal) : api.browser(botId, signal), [botId, primary])
  const refresh = useCallback(async (signal?: AbortSignal) => {
    try {
      const next = await load(signal)
      if (!signal?.aborted) { setStatus(next); setError('') }
    } catch (failure) {
      if (!signal?.aborted) setError(errorMessage(failure))
    }
  }, [load])
  useEffect(() => {
    if (!active) return
    const controller = new AbortController()
    void load(controller.signal)
      .then(next => { setStatus(next); setError('') })
      .catch((failure: unknown) => { if (!controller.signal.aborted) setError(errorMessage(failure)) })
    const timer = window.setInterval(() => void load(controller.signal)
      .then(next => { setStatus(next); setError('') })
      .catch(() => undefined), 5000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [active, load])
  return { status, error, refresh }
}

export function BrowserPanel({ bot, initialApp, onClose, primary = false }: { bot: Bot; initialApp?: string; onClose: () => void; primary?: boolean }) {
  const [frame, setFrame] = useState<string | null>(null)
  const [url, setUrl] = useState('')
  const [tabs, setTabs] = useState<Tab[]>([])
  const [address, setAddress] = useState('')
  const [editing, setEditing] = useState(false)
  const [link, setLink] = useState<Link>('connecting')
  const [notice, setNotice] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [resetting, setResetting] = useState(false)
  const socket = useRef<WebSocket | null>(null)
  const screen = useRef<HTMLDivElement>(null)
  const image = useRef<HTMLImageElement>(null)
  const lastMove = useRef(0)
  const { status, error: statusError, refresh } = useBrowserStatus(bot.id, true, primary)
  const startApp = attempt === 0 ? initialApp : undefined

  useEffect(() => {
    const ws = new WebSocket(primary ? browserPrimaryStreamUrl(startApp) : browserStreamUrl(bot.id, startApp))
    socket.current = ws
    ws.onopen = () => { setLink('live'); setNotice('') }
    ws.onmessage = event => {
      const message = parse(event.data)
      if (!message) return
      if (message.type === 'frame') setFrame(`data:image/jpeg;base64,${message.data}`)
      else if (message.type === 'state') { setUrl(message.url); setTabs(message.tabs) }
      else setNotice(message.message)
    }
    ws.onclose = event => {
      setLink('closed')
      if (event.reason) setNotice(event.reason)
    }
    return () => { ws.onclose = null; ws.close() }
  }, [bot.id, startApp, attempt, primary])

  const currentUrl = url === 'about:blank' ? '' : url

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
      send({ type: 'wheel', ...point(event.clientX, event.clientY), dx: event.deltaX, dy: event.deltaY })
    }
    element.addEventListener('wheel', onWheel, { passive: false })
    return () => element.removeEventListener('wheel', onWheel)
  }, [send, point])

  function mouse(action: 'down' | 'up' | 'move', event: MouseEvent<HTMLDivElement>) {
    if (action === 'move') {
      const now = performance.now()
      if (event.buttons === 0 && now - lastMove.current < 60) return
      lastMove.current = now
    }
    if (action === 'down') screen.current?.focus()
    send({ type: 'mouse', action, ...point(event.clientX, event.clientY), button: BUTTONS[event.button] ?? 'left', clicks: Math.max(1, event.detail) })
  }

  function key(event: KeyboardEvent<HTMLDivElement>) {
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
      await (primary ? api.resetBrowserPrimary() : api.resetBrowser(bot.id))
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

  const connected = status?.apps.filter(app => app.connected).length ?? 0
  return <div className="browser-overlay" role="dialog" aria-modal="true" aria-label={`Navegador de ${bot.name}`}>
    <div className="browser-window">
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
        {(status?.apps ?? []).map(app => <button key={app.id} className={`app-chip ${app.connected ? 'connected' : ''}`}
          title="Clique para abrir aqui; Ctrl+clique abre em nova aba"
          onClick={event => send({ type: event.ctrlKey || event.metaKey ? 'new_tab' : 'navigate', url: app.url })}>
          <span className="app-dot" />{app.name}{app.connected && <small>conectado</small>}
        </button>)}
        {status && !status.available && <span className="browser-warning">Serviço de navegador fora do ar</span>}
        {statusError && <span className="browser-warning">{statusError}</span>}
      </div>
      <div className="browser-screen" ref={screen} tabIndex={0}
        onMouseDown={event => mouse('down', event)} onMouseUp={event => mouse('up', event)} onMouseMove={event => mouse('move', event)}
        onContextMenu={event => event.preventDefault()} onKeyDown={key}
        onPaste={event => { const text = event.clipboardData.getData('text'); if (text) send({ type: 'text', text }) }}>
        {frame ? <img ref={image} src={frame} alt={`Tela do navegador de ${bot.name}`} draggable={false} />
          : <div className="browser-placeholder">
            {link === 'closed' ? 'Navegador desconectado.' : `Abrindo o navegador de ${bot.name}…`}
          </div>}
        {link !== 'live' && frame && <div className="browser-veil">{link === 'closed' ? 'Desconectado' : 'Reconectando…'}</div>}
      </div>
      <footer className="browser-footer">
        <span>{notice || 'Clique na tela para digitar. Os logins ficam salvos só no navegador deste bot.'}</span>
        <div>
          {link === 'closed' && <button className="secondary" onClick={() => { setLink('connecting'); setAttempt(value => value + 1) }}><RotateCw size={15} /> Reconectar</button>}
          <button className="text-button" disabled={resetting} onClick={() => void reset()}><Trash2 size={15} /> {resetting ? 'Limpando…' : 'Limpar logins'}</button>
        </div>
      </footer>
    </div>
  </div>
}
