import { Trash2, UsersRound, X } from 'lucide-react'
import { useState } from 'react'
import { errorMessage } from './api'
import type { Bot } from './api'
import { customersApi } from './customersApi'
import type { Customer, CustomerFollowup, CustomerPage } from './customersApi'
import { FollowupForm, kinds } from './FollowupForm'
import { Modal } from './Spaces'

const when = new Intl.DateTimeFormat('pt-BR', { day: 'numeric', month: 'short' })
const date = (value: string) => when.format(new Date(value)).replace('.', '')

function progress(item: CustomerFollowup) {
  const sent = `${item.attempts} de ${item.total} ${item.total === 1 ? 'mensagem enviada' : 'mensagens enviadas'}`
  if (item.status === 'stopped') return `${item.stop_reason}. ${sent}.`
  if (item.status === 'done') return `${sent}.`
  if (item.waiting) return `${item.bot_name} espera seu OK em Aprovações. ${sent}.`
  const next = Date.parse(item.next_at) <= Date.now() ? 'A próxima sai no próximo horário livre' : `A próxima é a partir de ${date(item.next_at)}`
  return `${sent}. ${next}.`
}
const states = { active: { label: 'Em andamento', tone: 'ok' }, done: { label: 'Terminou', tone: '' }, stopped: { label: 'Parado', tone: '' } }

/** O que os bots sabem de cada cliente, quem estão acompanhando e como parar ou apagar. */
export function CustomersView({ bots }: { bots: Bot[] }) {
  const [page, setPage] = useState<CustomerPage | null>(null)
  const [creating, setCreating] = useState(false)
  const [forgetting, setForgetting] = useState<Customer | null>(null)
  const [search, setSearch] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const load = () => customersApi.list().then(setPage)
  // Abre já carregando, sem efeito.
  const [loader] = useState(() => (element: HTMLElement | null) => {
    if (element) load().catch(failure => setError(errorMessage(failure)))
  })
  async function run(work: () => Promise<unknown>) {
    setBusy(true)
    setError('')
    try {
      await work()
      await load()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }
  function forgetAll(everyone: boolean) {
    const whose = everyone ? 'de toda a empresa, com todos os espaços' : 'desta lista'
    if (window.confirm(`Apagar o que os bots sabem dos clientes ${whose}? Os acompanhamentos param. As conversas e o registro de envios continuam. Não dá para desfazer.`)) void run(() => customersApi.forgetAll(everyone))
  }
  const items = page?.items.filter(item => item.name.toLowerCase().includes(search.trim().toLowerCase())) ?? []

  return <section className="list-page goals-page" ref={loader}>
    <div className="goals-top"><div><h1>Clientes</h1><p className="page-intro">Quem os bots acompanham e o que eles sabem de cada um.</p></div>
      <button className="primary" disabled={bots.length === 0} onClick={() => setCreating(true)}>Acompanhar cliente</button></div>
    {error && <p className="feedback" role="alert">{error}</p>}
    {page === null ? !error && <p className="loading" role="status">Carregando clientes…</p> : <>
      {page.items.length > 8 && <input className="customer-search" type="search" aria-label="Buscar cliente" placeholder="Buscar cliente" value={search} onChange={event => setSearch(event.target.value)} />}
      {page.items.length === 0 ? <div className="empty-state"><span className="empty-icon"><UsersRound size={23} /></span><h2>Nenhum cliente ainda</h2>
        <p>{bots.length === 0 ? 'Crie um bot pelo + da lateral para começar.' : 'Peça no chat, como “lembra a Maria do pagamento de R$ 120”, ou comece por aqui.'}</p></div>
        : items.length === 0 ? <p className="muted">Nenhum cliente com esse nome.</p>
        : <ul className="goal-list">{items.map(item => <li key={item.id} className="goal-card customer-card" aria-label={item.name}>
          <div className="goal-head"><h2>{item.name}</h2>{item.blocked && <span className="pill late">Pediu para parar</span>}</div>
          {item.followups.map(follow => <div key={follow.id} className="customer-followup">
            <p><strong>{kinds[follow.kind].label}</strong> <span className={`pill ${states[follow.status].tone}`}>{states[follow.status].label}</span></p>
            <p className="goal-source">{progress(follow)}</p>
            {follow.status === 'active' && <div className="goal-actions">
              {follow.kind === 'payment' && <button className="text-button small" disabled={busy} onClick={() => void run(() => customersApi.stop(follow.id, 'paid'))}>Já pagou</button>}
              <button className="text-button small" disabled={busy} onClick={() => void run(() => customersApi.stop(follow.id, 'optout'))}>Pediu para parar</button>
              <button className="text-button small" disabled={busy} onClick={() => void run(() => customersApi.stop(follow.id, 'manual'))}>Parar</button>
            </div>}
          </div>)}
          {item.notes.length > 0 && <ul className="customer-notes" aria-label={`O que os bots sabem de ${item.name}`}>{item.notes.map(note => <li key={note.id}>
            <span>{note.content}<small>{note.saved_by} anotou. Fica até {date(note.expires_at)}.</small></span>
            <button className="icon-button" disabled={busy} aria-label={`Apagar anotação: ${note.content}`} onClick={() => void run(() => customersApi.removeNote(note.id))}><X size={16} /></button></li>)}</ul>}
          <div className="goal-actions">
            {item.blocked && <button className="text-button small" disabled={busy} onClick={() => window.confirm(`${item.name} aceitou receber mensagens de novo?`) && void run(() => customersApi.allow(item.id))}>Voltar a permitir</button>}
            <button className="text-button small" disabled={busy} onClick={() => setForgetting(item)}><Trash2 size={13} /> Apagar memória</button>
          </div>
        </li>)}</ul>}
      <Settings key={`${page.keep_days}-${page.daily}`} page={page} busy={busy} save={(keep, daily) => void run(() => customersApi.save(keep, daily))} forgetAll={forgetAll} />
    </>}
    {creating && <FollowupForm title="Acompanhar cliente" botId={null} bots={bots} close={() => setCreating(false)}
      save={async (input, botId) => { await customersApi.follow(input, botId); await load() }} />}
    {forgetting && <ForgetDialog customer={forgetting} close={() => setForgetting(null)} done={load} />}
  </section>
}

function Settings({ page, busy, save, forgetAll }: { page: CustomerPage; busy: boolean; save: (keep: number, daily: number) => void; forgetAll: (everyone: boolean) => void }) {
  const admin = page.everyone !== null
  return <section className="customer-settings" aria-label="Limites e memória">
    <h2>Limites e memória</h2>
    {admin ? <div className="goal-pair">
      <label>Acompanhamentos por dia<select disabled={busy} value={page.daily} onChange={event => save(page.keep_days, Number(event.target.value))}>
        {[...new Set([0, 5, 10, 20, 30, page.daily])].sort((a, b) => a - b).map(value => <option key={value} value={value}>{value === 0 ? 'Desligado' : `Até ${value}`}</option>)}</select>
        <small>{page.used} {page.used === 1 ? 'usado' : 'usados'} hoje na empresa.</small></label>
      <label>Guardar o que os bots sabem<select disabled={busy} value={page.keep_days} onChange={event => save(Number(event.target.value), page.daily)}>
        <option value={30}>Por 30 dias</option><option value={90}>Por 90 dias</option><option value={180}>Por 6 meses</option><option value={365}>Por 1 ano</option></select>
        <small>Depois disso, a anotação é apagada sozinha.</small></label>
    </div> : <p className="goal-source">Até {page.daily} por dia na empresa, {page.used} hoje. As anotações ficam por {page.keep_days} dias.</p>}
    <p className="goal-source">Os bots chamam de segunda a sábado, das 9h às 18h, um cliente por vez, e nunca o mesmo cliente duas vezes em 3 dias.</p>
    <div className="goal-actions">
      {page.items.length > 0 && <button className="text-button small" disabled={busy} onClick={() => forgetAll(false)}><Trash2 size={13} /> Apagar todos desta lista</button>}
      {!!page.everyone && <button className="text-button small" disabled={busy} onClick={() => forgetAll(true)}><Trash2 size={13} /> Apagar da empresa inteira ({page.everyone})</button>}
    </div>
  </section>
}

function ForgetDialog({ customer, close, done }: { customer: Customer; close: () => void; done: () => Promise<void> }) {
  const [kept, setKept] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function forget() {
    setBusy(true)
    try {
      await customersApi.forget(customer.id, customer.mentions.map(item => item.id).filter(id => !kept.includes(id)))
      await done()
      close()
    } catch (failure) {
      setError(errorMessage(failure))
      setBusy(false)
    }
  }
  return <Modal label={`Apagar a memória de ${customer.name}`} onClose={close}>
    <h2>Apagar a memória de {customer.name}?</h2>
    <p>As anotações somem e os acompanhamentos param. As conversas do chat e o registro de mensagens enviadas continuam. Não dá para desfazer.</p>
    {customer.mentions.length > 0 && <><p>A memória geral também cita este nome. O que estiver marcado sai junto:</p>
      <ul className="import-list">{customer.mentions.map(item => <li key={item.id}><label><input type="checkbox" checked={!kept.includes(item.id)}
        onChange={event => setKept(current => event.target.checked ? current.filter(id => id !== item.id) : [...current, item.id])} /><span>{item.content}</span></label></li>)}</ul></>}
    {error && <p className="feedback" role="alert">{error}</p>}
    <div className="bot-delete-actions"><button className="secondary" disabled={busy} onClick={close}>Voltar</button>
      <button className="primary danger-confirm" disabled={busy} onClick={() => void forget()}>{busy ? 'Apagando…' : 'Apagar memória'}</button></div>
  </Modal>
}
