import { CircleAlert, CircleCheck, ExternalLink, Search, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { errorMessage } from './api'
import type { Bot } from './api'
import { Creature } from './Egg'
import { categories, disconnect, loadTools, openLogin, returnedTool, saveToken, setBot } from './pluginApps'
import type { Category, Tool } from './pluginApps'
import { AccountApps, accountMatch } from './AccountApps'
import { companyApi } from './companyApi'
import { labelOf } from './readable'
import './tools.css'

export function Logo({ tool }: { tool: Tool }) {
  return tool.logo ? <span className="tool-logo"><img src={tool.logo} alt="" width={24} height={24} /></span>
    : <span className="tool-logo letter" style={{ background: tool.color }} aria-hidden="true">{tool.name[0].toUpperCase()}</span>
}

function State({ tool }: { tool: Tool }) {
  if (tool.connected && tool.error) return <span className="tool-state warn"><CircleAlert size={14} /> Precisa reconectar</span>
  if (tool.connected) return <span className="tool-state ok"><CircleCheck size={14} /> {tool.bots.length ? `${tool.bots.length} ${tool.bots.length === 1 ? 'bot usa' : 'bots usam'}` : 'Conectado'}</span>
  return null
}

/** Uma ferramenta: conectar, colar a chave, escolher os bots e desconectar. */
function ToolDialog({ tool, bots, allowExternal, close, changed }: {
  tool: Tool; bots: Bot[]; allowExternal: boolean; close: () => void; changed: () => Promise<void>
}) {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [token, setToken] = useState('')
  // A chave muda na hora; se o servidor recusar, volta como estava.
  const [flipped, setFlipped] = useState<{ bot: string; enabled: boolean } | null>(null)

  async function act(name: string, work: () => Promise<unknown>) {
    setBusy(name)
    setError('')
    try {
      await work()
      if (name !== 'login') await changed()
    } catch (failure) {
      setError(errorMessage(failure))
      setBusy('')
      return
    }
    // No login a página vai embora: o botão fica ocupado até lá.
    if (name !== 'login') setBusy('')
  }

  function submitToken(event: FormEvent) {
    event.preventDefault()
    void act('token', async () => { await saveToken(tool, token.trim()); setToken('') })
  }

  function leave() {
    const question = tool.google ? 'Desconectar sua Conta Google? Todos os serviços do Google param nos seus bots.'
      : `Desconectar ${tool.name}? Seus bots perdem o acesso.`
    if (window.confirm(question)) void act('leave', async () => { await disconnect(tool); close() })
  }

  const everyone = bots.length > 0 && bots.every(bot => tool.bots.includes(bot.id))
  const locked = !allowExternal || !!busy
  return <dialog ref={element => { if (element && !element.open) element.showModal() }} className="template-dialog tool-dialog" aria-label={tool.name}
    onCancel={event => { event.preventDefault(); close() }} onClick={event => { if (event.target === event.currentTarget) close() }}>
    <header>
      <div className="template-card-heading"><Logo tool={tool} /><div><h2>{tool.name}</h2>
        <p className="template-help">{tool.connected ? tool.account ?? 'Conectado à sua conta' : categories.find(([id]) => id === tool.category)?.[1]}</p></div></div>
      <button type="button" className="icon-button" onClick={close} aria-label="Fechar"><X size={20} /></button>
    </header>
    <p>{tool.detail}</p>
    {tool.soon ? <div className="tool-note"><strong>Em breve</strong><p>{tool.soon}</p></div> : !tool.ready ? <div className="tool-note">
      <strong>Ainda não disponível</strong>
      <p>{tool.google ? 'O login do Google ainda não foi configurado neste servidor.'
        : `O ${tool.name} só aceita aplicativos cadastrados antes.`}</p>
      {!tool.google && <details><summary>Para quem administra o servidor</summary><p>{`Crie o aplicativo no painel do ${tool.name} e preencha MCP_OAUTH_${tool.id.toUpperCase()}_CLIENT_ID e MCP_OAUTH_${tool.id.toUpperCase()}_CLIENT_SECRET.`}</p></details>}
    </div> : <>
      {tool.login === 'token' && (!tool.connected || tool.error) && <form className="tool-token" onSubmit={submitToken}>
        <label>Chave de acesso
          <input type="password" autoComplete="off" value={token} disabled={locked} maxLength={4096} onChange={event => setToken(event.target.value)} /></label>
        <p className="template-help">{tool.token_help}</p>
        <button className="primary" disabled={locked || token.trim().length < 8}>{busy === 'token' ? 'Conferindo…' : 'Conectar'}</button>
      </form>}
      {tool.login !== 'token' && (!tool.connected || tool.error) && <>
        {tool.error && <p className="tool-note" role="status">{tool.error}</p>}
        <button type="button" className="primary tool-connect" disabled={locked} onClick={() => void act('login', () => openLogin(tool))}>
          <ExternalLink size={16} /> {busy === 'login' ? 'Abrindo o login…' : tool.connected ? 'Conectar de novo' : `Entrar com ${tool.google ? 'Google' : tool.name}`}</button>
        {!tool.connected && <p className="template-help">Você entra na página do {tool.google ? 'Google' : tool.name} e volta para cá. O ZaiZai nunca vê sua senha.</p>}
      </>}
    </>}
    {tool.connected && <>
      <div className="tool-bots-head"><h3>Quem pode usar</h3>
        {bots.length > 1 && <button type="button" className="text-button" disabled={locked} onClick={() => void act('all', async () => {
          for (const bot of bots) if (tool.bots.includes(bot.id) === everyone) await setBot(tool, bot.id, !everyone)
        })}>{everyone ? 'Tirar de todos' : 'Liberar para todos'}</button>}</div>
      {bots.length === 0 ? <p className="template-help">Você ainda não tem bots. Crie um e libere a ferramenta aqui.</p>
        : <ul className="tool-bots">{bots.map(bot => <li key={bot.id}><label className="plugin-switch-row">
          <span><Creature shape={bot.shape} color={bot.color} size={28} /> {bot.name}</span>
          <input type="checkbox" className="plugin-switch" checked={flipped?.bot === bot.id ? flipped.enabled : tool.bots.includes(bot.id)} disabled={locked} aria-label={`Permitir ${tool.name} para ${bot.name}`}
            onChange={event => { const enabled = event.target.checked; setFlipped({ bot: bot.id, enabled }); void act(bot.id, () => setBot(tool, bot.id, enabled)).finally(() => setFlipped(null)) }} />
        </label></li>)}</ul>}
      <p className="template-help">Ler roda direto. O que altera algo pede sua aprovação no chat, a menos que você ligue a autonomia do bot.</p>
      {tool.actions.length > 0 && <details className="tool-actions"><summary>O que os bots conseguem fazer ({tool.actions.length})</summary>
        <ul className="template-tools">{tool.actions.map(name => <li key={name} title={name}>{labelOf(name, tool.name)}</li>)}</ul></details>}
      <button type="button" className="text-button danger-text" disabled={!!busy} onClick={leave}>{busy === 'leave' ? 'Desconectando…' : tool.google ? 'Desconectar Conta Google' : 'Desconectar'}</button>
    </>}
    {!allowExternal && <p className="tool-note">O administrador desligou as integrações externas nesta empresa.</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
  </dialog>
}

function ToolCard({ tool, open }: { tool: Tool; open: () => void }) {
  return <li><button type="button" className="tool-card" onClick={open} aria-label={`${tool.connected ? 'Gerenciar' : tool.ready ? 'Conectar' : 'Ver'} ${tool.name}`}>
    <Logo tool={tool} />
    <span className="tool-card-text"><strong>{tool.name}</strong><span>{tool.detail}</span><State tool={tool} /></span>
    {!tool.connected && <span className={`tool-card-action${tool.ready ? '' : ' muted'}`}>{tool.ready ? 'Conectar' : 'Em breve'}</span>}
  </button></li>
}

/** Catálogo de ferramentas da tela de Integrações. */
export function PluginsSection({ allowExternal, returned, browse }: { allowExternal: boolean; returned: boolean; browse: (target: { id: string; app: string }) => void }) {
  const [data, setData] = useState<{ tools: Tool[]; bots: Bot[] } | null>(null)
  const [fit, setFit] = useState<string[]>([])
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState<Category | null>(null)
  const [selected, setSelected] = useState<string | null>(() => returned ? returnedTool() : null)

  useEffect(() => {
    const controller = new AbortController()
    companyApi.tools().then(ids => { if (!controller.signal.aborted) setFit(ids) }).catch(() => undefined)
    loadTools(controller.signal).then(result => { if (!controller.signal.aborted) setData(result) })
      .catch(failure => { if (!controller.signal.aborted) setError(errorMessage(failure)) })
    return () => controller.abort()
  }, [])

  if (error) return <p className="feedback" role="alert">{error}</p>
  if (!data) return <p className="loading" role="status">Carregando ferramentas…</p>
  const plain = (text: string) => text.normalize('NFD').replace(/[\p{M}.]/gu, '').toLowerCase()
  const found = data.tools.filter(tool => (!category || tool.category === category) && plain(`${tool.name} ${tool.detail}`).includes(plain(search.trim())))
  const connected = found.filter(tool => tool.connected)
  // Só na lista inteira: quem filtra ou busca já sabe o que quer.
  const suggested = category || search.trim() ? [] : fit.flatMap(id => found.filter(tool => tool.id === id && tool.ready && !tool.connected))
  const groups = categories.map(([id, label]) => ({ id, label, tools: found.filter(tool => tool.category === id && !tool.connected && !suggested.includes(tool)).sort((one, other) => Number(other.ready) - Number(one.ready)) }))
    .filter(group => group.tools.length)
  const tool = data.tools.find(item => item.id === selected)
  const grid = (tools: Tool[]) => <ul className="tool-grid">{tools.map(item => <ToolCard key={item.id} tool={item} open={() => setSelected(item.id)} />)}</ul>
  return <>
    {returned && <p className="integration-success" role="status"><CircleCheck size={16} /> {tool ? `${tool.name} conectado. Escolha quais bots podem usar.` : 'Conta conectada.'}</p>}
    <div className="marketplace-filters">
      <div className="marketplace-tabs" role="group" aria-label="Categorias">
        <button type="button" className="secondary" aria-pressed={!category} onClick={() => setCategory(null)}>Todas</button>
        {categories.map(([id, label]) => <button key={id} type="button" className="secondary" aria-pressed={category === id} onClick={() => setCategory(id)}>{label}</button>)}
      </div>
      <label className="marketplace-search tool-search"><Search size={17} aria-hidden="true" />
        <input type="search" aria-label="Buscar ferramentas" placeholder="Buscar ferramentas" value={search} maxLength={80} onChange={event => setSearch(event.target.value)} /></label>
    </div>
    {!allowExternal && <p className="tool-note">O administrador desligou as integrações externas nesta empresa.</p>}
    {(!category || search.trim()) && <AccountApps bots={data.bots} search={plain(search.trim())} fit={fit} browse={browse} />}
    {suggested.length > 0 && <section className="tool-group"><h2>Sugeridas para a sua empresa</h2>{grid(suggested)}</section>}
    {connected.length > 0 && <section className="tool-group"><h2>Conectadas</h2>{grid(connected)}</section>}
    {groups.map(group => <section key={group.id} className="tool-group"><h2>{group.label}</h2>{grid(group.tools)}</section>)}
    {found.length === 0 && !accountMatch(plain(search.trim())) && <p className="template-empty">Nenhuma ferramenta com esse nome. Em Avançado você conecta qualquer servidor MCP pelo endereço.</p>}
    {tool && <ToolDialog key={tool.id} tool={tool} bots={data.bots} allowExternal={allowExternal} close={() => setSelected(null)}
      changed={async () => setData(await loadTools())} />}
  </>
}
