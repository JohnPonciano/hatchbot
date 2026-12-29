import { Check, ChevronsUpDown, Copy, MoveRight, Pencil, Plus, Trash2, UserRound, UsersRound, X } from 'lucide-react'
import { useCallback, useId, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { errorMessage } from './api'
import type { Bot, Message, User } from './api'
import { SpaceCompany } from './SpaceCompany'
import { spacesApi } from './spacesApi'
import type { Space, SpaceList } from './spacesApi'

export const personOf = (user: User) => user.person_id ?? user.id
export const plural = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`

/** Janela modal. Abre ao montar e carrega o que precisa pelo ref, sem efeito. */
export function Modal({ label, className = '', onClose, onOpen, children }: {
  label: string; className?: string; onClose: () => void; onOpen?: () => void; children: ReactNode
}) {
  const [show] = useState(() => (element: HTMLDialogElement | null) => {
    if (element && !element.open) {
      element.showModal()
      onOpen?.()
    }
  })
  return <dialog ref={show} className={`bot-delete-dialog space-dialog ${className}`} aria-label={label}
    onCancel={event => { event.preventDefault(); onClose() }}
    onClick={event => { if (event.target === event.currentTarget) onClose() }}>{children}</dialog>
}

export function useSpaces() {
  const [data, setData] = useState<SpaceList | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const load = useCallback(async () => {
    try {
      setData(await spacesApi.list())
    } catch (failure) {
      setError(errorMessage(failure))
    }
  }, [])
  const run = useCallback(async (action: () => Promise<void>) => {
    setBusy(true)
    setError('')
    try {
      await action()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }, [])
  return { data, busy, error, load, run }
}

/** No menu da conta: onde a pessoa está, nos próprios bots ou em um espaço da equipe, e a troca. */
export function SpaceButton({ user, onOpen }: { user: User; onOpen: () => void }) {
  if (user.company_access || user.impersonated_by) return null
  return <button role="menuitem" className="rail-link space-link" aria-haspopup="dialog" onClick={onOpen}>
    {user.space ? <UsersRound size={16} /> : <UserRound size={16} />}
    <span>{user.space?.name ?? 'Meus bots'}</span><ChevronsUpDown size={14} />
  </button>
}

/** Quem escreveu, quando a conversa é da equipe e a mensagem é de outra pessoa. */
export function MessageAuthor({ message, user }: { message: Message; user: User }) {
  const author = message.role === 'user' && message.payload && 'author' in message.payload ? message.payload.author : null
  return typeof author === 'string' && author !== user.name ? <small className="message-author">{author}</small> : null
}

export function SpacesDialog({ user, onClose, onSwitched }: { user: User; onClose: () => void; onSwitched: () => Promise<void> }) {
  const { data, busy, error, load, run } = useSpaces()
  const [editing, setEditing] = useState<Space | 'new' | null>(null)
  // O espaço que acabou de nascer: falta dizer qual empresa ele atende.
  const [created, setCreated] = useState<{ id: string; name: string } | null>(null)

  const go = (id: string | null) => void run(async () => {
    if (id !== (user.space?.id ?? null)) {
      await spacesApi.open(id)
      await onSwitched()
    }
    onClose()
  })

  if (created) return <SpaceCompany space={created} onDone={() => void onSwitched().then(onClose)} />
  return <Modal label="Espaços de trabalho" onClose={onClose} onOpen={() => void load()}>
    <header><h2>{editing === null ? 'Espaços de trabalho' : editing === 'new' ? 'Novo espaço' : `Editar ${editing.name}`}</h2>
      <button type="button" className="icon-button" aria-label="Fechar" onClick={onClose}><X size={18} /></button></header>
    {error && <p className="feedback" role="alert">{error}</p>}
    {!data ? !error && <p role="status" className="muted">Carregando…</p>
      : editing ? <SpaceForm key={editing === 'new' ? 'new' : editing.id} space={editing === 'new' ? null : editing} me={personOf(user)}
        people={data.people} busy={busy} cancel={() => setEditing(null)}
        save={(name, members) => void run(async () => {
          if (editing === 'new') {
            const { id } = await spacesApi.create(name, members)
            await spacesApi.open(id)
            return setCreated({ id, name })
          } else await spacesApi.update(editing.id, name, members)
          await onSwitched()
          onClose()
        })}
        remove={() => void run(async () => {
          if (editing === 'new') return
          await spacesApi.remove(editing.id)
          await onSwitched()
          onClose()
        })} />
      : <>
        <p className="muted">Em um espaço, a equipe usa os mesmos bots e vê as mesmas conversas.</p>
        <ul className="space-list">
          <li><button type="button" disabled={busy} aria-current={!user.space} onClick={() => go(null)}>
            <span className="space-icon"><UserRound size={18} /></span>
            <span><strong>Meus bots</strong><small>Só você vê</small></span>{!user.space && <Check size={17} />}</button></li>
          {data.spaces.map(space => <li key={space.id}>
            <button type="button" disabled={busy || !space.member} aria-current={user.space?.id === space.id} onClick={() => go(space.id)}>
              <span className="space-icon"><UsersRound size={18} /></span>
              <span><strong>{space.name}</strong><small>{plural(space.bots, 'bot', 'bots')} · {plural(space.members.length, 'pessoa', 'pessoas')}
                {!space.member && ' · você não participa'}</small></span>
              {user.space?.id === space.id && <Check size={17} />}</button>
            {space.can_manage && <button type="button" className="icon-button" aria-label={`Editar ${space.name}`} onClick={() => setEditing(space)}>
              <Pencil size={16} /></button>}
          </li>)}
        </ul>
        <div className="bot-delete-actions"><button type="button" className="secondary" onClick={() => setEditing('new')}><Plus size={16} /> Novo espaço</button></div>
      </>}
  </Modal>
}

/** Quem participa. locked: quem está criando não pode se tirar. */
export function SpacePeople({ people, members, me, locked, onChange }: {
  people: SpaceList['people']; members: string[]; me: string; locked: boolean; onChange: (members: string[]) => void
}) {
  return <fieldset className="space-people"><legend>Quem participa</legend>
    {people.map(person => <label key={person.id}>
      <input type="checkbox" checked={members.includes(person.id)} disabled={locked && person.id === me}
        onChange={event => onChange(event.target.checked ? [...members, person.id] : members.filter(id => id !== person.id))} />
      <span><strong>{person.name}{person.id === me && ' (você)'}</strong><small>{person.email}</small></span>
    </label>)}
    {people.length === 1 && <p className="muted">Por enquanto só você está na empresa. Quem administra convida a equipe em Empresa, no menu da conta.</p>}
  </fieldset>
}

function SpaceForm({ space, people, me, busy, save, remove, cancel }: {
  space: Space | null; people: SpaceList['people']; me: string; busy: boolean
  save: (name: string, members: string[]) => void; remove: () => void; cancel: () => void
}) {
  const [name, setName] = useState(space?.name ?? '')
  const [members, setMembers] = useState(space?.members ?? [me])
  const field = useId()

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    save(name, members)
  }

  return <form onSubmit={submit}>
    <label className="space-name" htmlFor={field}>Nome</label>
    <input id={field} autoFocus required maxLength={40} placeholder="Ex.: Atendimento da loja" value={name} onChange={event => setName(event.target.value)} />
    <SpacePeople people={people} members={members} me={me} locked={!space} onChange={setMembers} />
    <p className="muted">Quem participa lê todas as conversas dos bots deste espaço e pode usar as contas conectadas neles.</p>
    <div className="bot-delete-actions">
      {space && <button type="button" className="secondary space-remove" disabled={busy} onClick={remove}><Trash2 size={16} /> Excluir espaço</button>}
      <button type="button" className="secondary" disabled={busy} onClick={cancel}>Voltar</button>
      <button className="primary" disabled={busy || !name.trim()}>{busy ? 'Salvando…' : space ? 'Salvar' : 'Criar e abrir'}</button>
    </div>
  </form>
}

/** Copiar ou mover um bot entre os bots da pessoa e os espaços dela. */
export function TransferDialog({ bot, user, onClose, onMoved, onSwitched }: {
  bot: Bot; user: User; onClose: () => void; onMoved: () => void; onSwitched: () => Promise<void>
}) {
  const { data, busy, error, load, run } = useSpaces()
  const [target, setTarget] = useState<string | undefined>()
  const [mode, setMode] = useState<'copy' | 'move'>('copy')
  const [done, setDone] = useState(false)
  const canMove = !user.space || user.space.can_manage
  const places = [
    ...(user.space ? [{ id: '', name: 'Meus bots', shared: false }] : []),
    ...(data?.spaces.filter(space => space.member && space.id !== user.space?.id).map(space => ({ id: space.id, name: space.name, shared: true })) ?? []),
  ]
  const chosen = places.find(place => place.id === target) ?? places[0]

  return <Modal label={`Levar ${bot.name} para outro espaço`} onClose={() => { if (!busy) { if (done && mode === 'move') onMoved(); onClose() } }} onOpen={() => void load()}>
    <header><h2>{done ? 'Pronto' : `Levar ${bot.name} para um espaço`}</h2></header>
    {error && <p className="feedback" role="alert">{error}</p>}
    {done && chosen ? <>
      <p role="status">{bot.name} {mode === 'copy' ? 'ganhou uma cópia em' : 'agora está em'} <strong>{chosen.name}</strong>.</p>
      <div className="bot-delete-actions">
        <button type="button" className="secondary" disabled={busy} onClick={() => { if (mode === 'move') onMoved(); onClose() }}>Ficar aqui</button>
        <button type="button" className="primary" autoFocus disabled={busy} onClick={() => void run(async () => {
          await spacesApi.open(chosen.id || null)
          await onSwitched()
          onClose()
        })}>Abrir {chosen.name}</button>
      </div>
    </> : !data ? !error && <p role="status" className="muted">Carregando…</p>
      : !chosen ? <>
        <p>Você ainda não participa de nenhum espaço. Crie um em “Meus bots”, no menu do seu nome, e volte aqui.</p>
        <div className="bot-delete-actions"><button type="button" className="primary" onClick={onClose}>Entendi</button></div>
      </> : <>
        <fieldset className="space-people"><legend>Para onde</legend>
          {places.map(place => <label key={place.id}>
            <input type="radio" name="place" checked={chosen.id === place.id} onChange={() => setTarget(place.id)} />
            <span><strong>{place.name}</strong></span></label>)}
        </fieldset>
        <fieldset className="space-people"><legend>Como</legend>
          <label><input type="radio" name="mode" checked={mode === 'copy'} onChange={() => setMode('copy')} />
            <span><strong><Copy size={14} /> Copiar</strong><small>Nasce um bot igual, sem as conversas e sem contas conectadas. O original fica onde está.</small></span></label>
          <label><input type="radio" name="mode" checked={mode === 'move'} disabled={!canMove} onChange={() => setMode('move')} />
            <span><strong><MoveRight size={14} /> Mover</strong><small>{canMove
              ? 'Leva conversas, rotinas, vigias e contas conectadas no navegador dele.' : 'Só quem administra este espaço pode tirar um bot dele.'}</small></span></label>
        </fieldset>
        {mode === 'move' && chosen.shared && <p className="space-warning" role="status">
          Todos em {chosen.name} vão ler as conversas que você já teve com {bot.name} e poder usar as contas conectadas nesse bot. Ele volta a pedir aprovação para agir.
        </p>}
        <div className="bot-delete-actions">
          <button type="button" className="secondary" disabled={busy} onClick={onClose}>Cancelar</button>
          <button type="button" className="primary" disabled={busy} onClick={() => void run(async () => {
            await spacesApi.transfer(bot.id, chosen.id || null, mode)
            setDone(true)
          })}>{busy ? 'Levando…' : mode === 'copy' ? 'Copiar bot' : 'Mover bot'}</button>
        </div>
      </>}
  </Modal>
}
