import { useEffect, useRef } from 'react'
import type { BotColor, BotShape } from './api'
import { colors } from './catalog'

export type EggState = 'idle' | 'wobble' | 'cracking' | 'hatched'

/* ---------- Olhar que segue o mouse ----------
 * Um único listener global agenda um frame por movimento; cada bonequinho registra um
 * observador que ajusta o próprio transform direto no DOM, sem re-render do React.
 */
const watchers = new Set<() => void>()
const pointer = { x: 0, y: 0, active: false }
let frame = 0
let idleTimer = 0
let reduceMotion: MediaQueryList | null = null

function flush() {
  frame = 0
  watchers.forEach(watch => watch())
}

function schedule() {
  if (!frame) frame = window.requestAnimationFrame(flush)
}

function onMove(event: PointerEvent) {
  pointer.x = event.clientX
  pointer.y = event.clientY
  pointer.active = true
  window.clearTimeout(idleTimer)
  idleTimer = window.setTimeout(() => { pointer.active = false; schedule() }, 3500)
  schedule()
}

function onLeave() {
  pointer.active = false
  schedule()
}

function watch(callback: () => void) {
  if (watchers.size === 0) {
    reduceMotion ??= window.matchMedia('(prefers-reduced-motion: reduce)')
    window.addEventListener('pointermove', onMove, { passive: true })
    document.documentElement.addEventListener('pointerleave', onLeave)
    window.addEventListener('scroll', schedule, { passive: true, capture: true })
  }
  watchers.add(callback)
  callback()
  return () => {
    watchers.delete(callback)
    if (watchers.size === 0) {
      window.removeEventListener('pointermove', onMove)
      document.documentElement.removeEventListener('pointerleave', onLeave)
      window.removeEventListener('scroll', schedule, { capture: true })
      window.clearTimeout(idleTimer)
      window.cancelAnimationFrame(frame)
      frame = 0
    }
  }
}

function Body({ shape }: { shape: BotShape }) {
  switch (shape) {
    case 'square':
      return <rect x="15" y="15" width="70" height="70" rx="17" transform="rotate(-12 50 50)" />
    case 'flower':
      return <g>
        {[0, 60, 120, 180, 240, 300].map(angle => <circle key={angle} r="21"
          cx={50 + 24 * Math.cos(angle * Math.PI / 180)} cy={50 + 24 * Math.sin(angle * Math.PI / 180)} />)}
        <circle cx="50" cy="50" r="28" />
      </g>
    case 'star':
      return <path d="M50 4 C57 31 69 43 96 50 C69 57 57 69 50 96 C43 69 31 57 4 50 C31 43 43 31 50 4 Z" strokeLinejoin="round" strokeWidth="10" stroke="currentColor" />
    case 'clover':
      return <g><circle cx="35" cy="37" r="23" /><circle cx="65" cy="35" r="23" /><circle cx="64" cy="64" r="23" /><circle cx="35" cy="64" r="22" /></g>
    case 'bean':
      return <rect x="6" y="27" width="88" height="48" rx="24" transform="rotate(-10 50 50)" />
    default:
      return <circle cx="50" cy="50" r="45" />
  }
}

const eyes: Record<BotShape, { x: number; y: number }> = {
  round: { x: 44, y: 34 }, square: { x: 44, y: 36 }, flower: { x: 44, y: 38 },
  star: { x: 44, y: 40 }, clover: { x: 44, y: 38 }, bean: { x: 46, y: 38 },
}

/** O bonequinho do bot: formato + cor + olhinhos que acompanham o cursor. */
export function Creature({ shape, color, size = 40, className = '' }: {
  shape: BotShape; color: BotColor; size?: number; className?: string
}) {
  const svg = useRef<SVGSVGElement>(null)
  const lean = useRef<SVGGElement>(null)
  const look = useRef<SVGGElement>(null)
  const eye = eyes[shape]

  useEffect(() => watch(() => {
    const root = svg.current
    const body = lean.current
    const gaze = look.current
    if (!root || !body || !gaze) return
    if (!pointer.active || reduceMotion?.matches) {
      gaze.style.transform = ''
      body.style.transform = ''
      return
    }
    const box = root.getBoundingClientRect()
    if (box.width === 0 || box.bottom < 0 || box.top > window.innerHeight) return
    const dx = pointer.x - (box.left + box.width / 2)
    const dy = pointer.y - (box.top + box.height * 0.42)
    const distance = Math.hypot(dx, dy) || 1
    const reach = Math.min(1, distance / 140)
    const x = dx / distance * 6 * reach
    const y = dy / distance * 5 * reach
    const near = distance < box.width * 0.75
    gaze.style.transform = `translate(${x.toFixed(2)}px, ${y.toFixed(2)}px)${near ? ' scale(1.15)' : ''}`
    const pull = Math.max(0, 1 - distance / (box.width * 4 + 120))
    const tilt = Math.max(-1, Math.min(1, dx / 120)) * 7 * pull
    body.style.transform = `rotate(${tilt.toFixed(2)}deg)`
  }), [])

  function boing() {
    if (reduceMotion?.matches) return
    svg.current?.animate([
      { transform: 'scale(1, 1)' },
      { transform: 'scale(1.12, .86)', offset: .3 },
      { transform: 'scale(.94, 1.08)', offset: .65 },
      { transform: 'scale(1, 1)' },
    ], { duration: 420, easing: 'ease-out' })
  }

  return <svg ref={svg} className={`creature ${className}`} width={size} height={size} viewBox="0 0 100 100"
    style={{ color: colors[color].hex }} aria-hidden="true" onPointerDown={boing}>
    <g ref={lean} style={{ transformOrigin: '50px 88px', transition: 'transform .35s ease-out' }}>
      <g fill="currentColor"><Body shape={shape} /></g>
      <g ref={look} style={{ transformOrigin: `${eye.x + 7}px ${eye.y + 8}px`, transition: 'transform .14s ease-out' }}>
        <g fill="#141414" className="creature-eyes">
          <rect x={eye.x - 4} y={eye.y} width="7" height="17" rx="3.5" transform={`rotate(-8 ${eye.x} ${eye.y + 8})`} />
          <rect x={eye.x + 10} y={eye.y - 1} width="7" height="17" rx="3.5" transform={`rotate(-8 ${eye.x + 14} ${eye.y + 8})`} />
        </g>
      </g>
    </g>
  </svg>
}

export function Egg({ color, shape, state }: { color: BotColor; shape: BotShape; state: EggState }) {
  return <div className={`egg-stage ${state}`} aria-hidden="true">
    <div className="egg-shadow" />
    <div className="egg">
      <div className="egg-shell egg-top" />
      <div className="egg-shell egg-bottom" />
      <svg className="egg-crack" viewBox="0 0 100 100" preserveAspectRatio="none">
        <polyline points="0,50 10,44 20,52 30,44 40,52 50,44 60,52 70,44 80,52 90,44 100,50" />
      </svg>
    </div>
    <div className="hatchling"><Creature shape={shape} color={color} size={150} /></div>
  </div>
}

export function BotAvatar({ color = 'teal', shape = 'round', size = 32 }: { name?: string; color?: BotColor; shape?: BotShape; size?: number }) {
  return <Creature shape={shape} color={color} size={size} className="bot-avatar" />
}
