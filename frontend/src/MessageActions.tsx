import { Check, Copy, Ellipsis, Pencil, Repeat } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { errorMessage } from './api'
import type { Message } from './api'

export type MessageAnchor = { message: Message; x: number; y: number; trigger: HTMLButtonElement | null }

const interactive = (target: EventTarget | null) =>
  target instanceof Element && Boolean(target.closest('a,button,input,textarea,select,video,audio'))

export function ChatMessageArticle({ message, time, children, onActions }: {
  message: Message; time: string; children: ReactNode; onActions: (anchor: MessageAnchor) => void;
}) {
  const button = useRef<HTMLButtonElement>(null)
  const press = useRef<{ id: number; x: number; y: number; timer: number } | null>(null)
  const touchFired = useRef(false)
  const actionable = message.id !== Number.MAX_SAFE_INTEGER && (message.kind ?? 'text') === 'text'
    && (message.role === 'user' || Boolean(message.content.trim()))

  useEffect(() => () => {
    if (press.current) window.clearTimeout(press.current.timer)
  }, [])

  function cancelPress() {
    if (press.current) window.clearTimeout(press.current.timer)
    press.current = null
  }

  function open(x: number, y: number) {
    onActions({ message, x, y, trigger: button.current })
  }

  return <article className={`message ${message.role} kind-${message.kind ?? 'text'} ${actionable ? 'message-actionable' : ''}`}
    title={time}
    onContextMenu={event => {
      if (!actionable || interactive(event.target)) return
      cancelPress()
      event.preventDefault()
      if (!touchFired.current) open(event.clientX, event.clientY)
    }}
    onPointerDown={event => {
      touchFired.current = false
      cancelPress()
      if (!actionable || event.pointerType === 'mouse' || !event.isPrimary || interactive(event.target)) return
      const { clientX: x, clientY: y, pointerId: id } = event
      press.current = { x, y, id, timer: window.setTimeout(() => {
        press.current = null
        touchFired.current = true
        open(x, y)
      }, 500) }
    }}
    onPointerMove={event => {
      const active = press.current
      if (active && (event.pointerId !== active.id || Math.hypot(event.clientX - active.x, event.clientY - active.y) > 10)) {
        cancelPress()
      }
    }}
    onPointerUp={cancelPress} onPointerCancel={cancelPress} onPointerLeave={cancelPress}>
    {children}
    {actionable && <button type="button" ref={button} className="icon-button message-more"
      aria-label="Opções da mensagem" aria-haspopup="menu" onClick={event => {
        const rect = event.currentTarget.getBoundingClientRect()
        open(rect.right, rect.bottom)
      }}><Ellipsis size={16} /></button>}
  </article>
}

export async function copyMessageText(text: string) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      return
    }
  } catch {
    // Alguns navegadores locais bloqueiam a API de clipboard.
  }
  const field = document.createElement('textarea')
  field.value = text
  field.setAttribute('readonly', '')
  field.style.cssText = 'position:fixed;top:0;left:0;opacity:0'
  document.body.append(field)
  field.focus({ preventScroll: true })
  field.select()
  try {
    if (!document.execCommand('copy')) throw new Error('O navegador não conseguiu copiar o texto.')
  } finally {
    field.remove()
  }
}

export function MessageMenu({ anchor, dismiss, edit, copy, schedule }: {
  schedule?: () => void; anchor: MessageAnchor; dismiss: () => void; edit: () => void; copy: () => void;
}) {
  const menu = useRef<HTMLDivElement>(null)
  const canEdit = anchor.message.role === 'user'
  const canCopy = Boolean(anchor.message.content.trim())

  useEffect(() => {
    menu.current?.querySelector('button')?.focus({ preventScroll: true })
    function outside(event: PointerEvent) {
      if (event.target instanceof Node && !menu.current?.contains(event.target)) dismiss()
    }
    document.addEventListener('pointerdown', outside)
    window.addEventListener('scroll', dismiss, true)
    window.addEventListener('resize', dismiss)
    return () => {
      document.removeEventListener('pointerdown', outside)
      window.removeEventListener('scroll', dismiss, true)
      window.removeEventListener('resize', dismiss)
    }
  }, [anchor, dismiss])

  return <div ref={menu} className="bot-context-menu message-context-menu" role="menu" aria-label="Opções da mensagem"
    style={{ left: Math.max(8, Math.min(anchor.x, innerWidth - 212)), top: Math.max(8, Math.min(anchor.y, innerHeight - (schedule ? 164 : 112))) }}
    onBlur={event => {
      if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) dismiss()
    }}
    onKeyDown={event => {
      if (event.key === 'Escape') {
        event.preventDefault()
        dismiss()
        anchor.trigger?.focus({ preventScroll: true })
      } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault()
        const items = Array.from(event.currentTarget.querySelectorAll('button'))
        const index = items.findIndex(item => item === document.activeElement)
        items[(index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length]?.focus()
      }
    }}>
    {canCopy && <button type="button" role="menuitem" onClick={copy}><Copy size={17} /> Copiar texto</button>}
    {canEdit && canCopy && schedule && <button type="button" role="menuitem" onClick={schedule}><Repeat size={17} /> Criar rotina</button>}
    {canEdit && <button type="button" role="menuitem" onClick={edit}><Pencil size={17} /> Editar mensagem</button>}
  </div>
}

export function EditMessageDialog({ message, close, save }: {
  message: Message; close: () => void; save: (content: string) => Promise<void>;
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const title = useId()
  const [content, setContent] = useState(message.content)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (saving || !content.trim()) return
    setSaving(true)
    setError('')
    try {
      await save(content.trim())
      close()
    } catch (failure) {
      setError(errorMessage(failure))
      setSaving(false)
    }
  }

  return <dialog ref={dialog} className="bot-delete-dialog edit-message-dialog" aria-labelledby={title}
    onCancel={event => { event.preventDefault(); if (!saving) close() }}>
    <h2 id={title}>Editar mensagem</h2>
    <form onSubmit={event => void submit(event)}>
      <textarea aria-label="Texto da mensagem" autoFocus value={content} maxLength={2000} rows={4} disabled={saving}
        onChange={event => setContent(event.target.value)} />
      {error && <p className="feedback" role="alert">{error}</p>}
      <div className="bot-delete-actions">
        <button type="button" className="secondary" disabled={saving} onClick={close}>Cancelar</button>
        <button type="submit" className="primary" disabled={saving || !content.trim()}>
          <Check size={16} /> {saving ? 'Reenviando…' : 'Salvar e reenviar'}
        </button>
      </div>
    </form>
  </dialog>
}
