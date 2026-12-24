import { MoveRight, Pin, PinOff, Settings2, Trash2, UsersRound } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { api, errorMessage } from './api'
import type { Bot, BrowserStatus } from './api'

export type BotMenuAnchor = { bot: Bot; x: number; y: number; trigger: HTMLButtonElement }

export function BotActionsMenu({ anchor, dismiss, settings, togglePin, remove, moveTargets, onMove, onTransfer }: {
  anchor: BotMenuAnchor; dismiss: () => void; settings: () => void; togglePin: () => void; remove?: () => void; onTransfer?: () => void;
  moveTargets?: Bot[]; onMove?: (target: Bot) => void;
}) {
  const menu = useRef<HTMLDivElement>(null)

  useEffect(() => {
    menu.current?.querySelector('button')?.focus()
    function outside(event: PointerEvent) {
      if (event.target instanceof Node && !menu.current?.contains(event.target)) dismiss()
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [anchor, dismiss])

  return <div ref={menu} className="bot-context-menu" role="menu" aria-label={`Opções de ${anchor.bot.name}`}
    style={{ left: Math.max(8, Math.min(anchor.x, innerWidth - 220)), top: Math.max(8, Math.min(anchor.y, innerHeight - 384)) }}
    onBlur={event => {
      if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) dismiss()
    }}
    onKeyDown={event => {
      if (event.key === 'Escape') {
        event.preventDefault()
        dismiss()
        anchor.trigger.focus()
      } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault()
        const items = Array.from(event.currentTarget.querySelectorAll('button'))
        const index = items.findIndex(item => item === document.activeElement)
        items[(index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length]?.focus()
      }
    }}>
    <button type="button" role="menuitem" onClick={settings}><Settings2 size={17} /> Configurações</button>
    <button type="button" role="menuitem" onClick={togglePin}>{anchor.bot.pinned
      ? <><PinOff size={17} /> Desafixar do topo</> : <><Pin size={17} /> Fixar no topo</>}</button>
    {onTransfer && <button type="button" role="menuitem" onClick={onTransfer}><UsersRound size={17} /> Levar para um espaço</button>}
    {moveTargets && onMove && moveTargets.length > 0 && <>
      <div className="bot-menu-label">Mover conversa para</div>
      {moveTargets.map(target => <button key={target.id} type="button" role="menuitem"
        onClick={() => onMove(target)}><MoveRight size={17} /> {target.name}</button>)}
    </>}
    {remove && <button type="button" role="menuitem" className="danger-action" onClick={remove}><Trash2 size={17} /> Excluir bot</button>}
  </div>
}

export function DeleteBotDialog({ bot, close, deleted }: {
  bot: Bot; close: () => void; deleted: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const title = useId()
  const details = useId()
  const [status, setStatus] = useState<BrowserStatus | null>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void api.browser(bot.id, controller.signal)
      .then(result => { if (!controller.signal.aborted) setStatus(result) })
      .catch(() => { if (!controller.signal.aborted) setStatus(null) })
    return () => controller.abort()
  }, [bot.id])

  async function confirm() {
    setBusy(true)
    setError('')
    try {
      await api.deleteBot(bot.id)
      deleted()
    } catch (failure) {
      setError(errorMessage(failure))
      setBusy(false)
    }
  }

  return <dialog ref={dialog} className="bot-delete-dialog" aria-labelledby={title} aria-describedby={details}
    onCancel={event => { event.preventDefault(); if (!busy) close() }}>
    <h2 id={title}>Excluir {bot.name}?</h2>
    <div id={details}>
      <p>A conversa, as tarefas e as rotinas deste bot serão apagadas. A exclusão é permanente.</p>
      {status === undefined && <p role="status">Verificando o navegador do bot…</p>}
      {(status?.running || status?.has_profile) && <p className="browser-delete-warning">
        O navegador do bot será encerrado, e todo o perfil dele será apagado, incluindo contas conectadas, cookies e dados dos sites.
      </p>}
      {status !== undefined && !status?.available && <p className="browser-delete-warning">
        Não foi possível verificar o navegador. Se houver um perfil, o navegador será encerrado e os dados dele serão apagados ao excluir.
      </p>}
    </div>
    {error && <p className="feedback" role="alert">{error}</p>}
    <div className="bot-delete-actions">
      <button type="button" className="secondary" autoFocus disabled={busy} onClick={close}>Cancelar</button>
      <button type="button" className="primary danger-confirm" disabled={busy || status === undefined}
        onClick={() => void confirm()}>{busy ? 'Excluindo…' : 'Excluir bot'}</button>
    </div>
  </dialog>
}
