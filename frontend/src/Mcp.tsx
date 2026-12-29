import { Check, Eye, PencilLine, Plug, RefreshCw, ShieldCheck, Sparkles, Trash2, Wrench } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, errorMessage } from './api'
import { ToolArguments, ToolResult } from './ToolData'
import { labelOf } from './readable'
import type { JsonRecord } from './readable'
import type { InstallMcpPayload, McpCallPayload, McpServer } from './api'

const callStatus: Record<McpCallPayload['status'], string> = {
  review: 'Esperando sua aprovação',
  queued: 'Aprovado, na fila',
  running: 'Rodando…',
  done: 'Concluído',
  rejected: 'Recusado',
  error: 'Deu erro',
}

/** Cartão de uma chamada de ferramenta MCP: leitura que já rodou ou ação esperando aprovação. */
export function McpCallCard({ payload, approvalId, onChanged, report }: {
  payload: McpCallPayload; approvalId?: string | null; onChanged: () => void; report: (error: unknown) => void;
}) {
  const [busy, setBusy] = useState<string | null>(null)

  async function decide(decision: 'approve' | 'reject', scope: 'once' | 'conversation' | 'bot' | 'recipient' = 'once') {
    if (!approvalId) return
    setBusy(scope === 'once' ? decision : `${decision}-${scope}`)
    try {
      await api.decide(approvalId, decision, undefined, scope)
      onChanged()
    } catch (error) {
      report(error)
    } finally {
      setBusy(null)
    }
  }

  const asking = payload.status === 'review' && !!approvalId
  const statusText = payload.allowed_by && payload.status === 'done'
    ? { bot: 'Feito pela permissão salva: sempre para este agente', conversation: 'Feito pela permissão salva: nesta conversa',
      recipient: 'Feito pela permissão salva: sempre para este contato',
      notify: 'Feito sem perguntar: nível “Faz e me avisa”', full: 'Feito sem perguntar: nível “Faz tudo”' }[payload.allowed_by]
    : payload.scope && payload.status !== 'review'
      ? payload.scope === 'bot' ? 'Aprovado: sempre para este agente' : payload.scope === 'recipient' ? `Aprovado: sempre para ${payload.recipient}` : 'Aprovado: nesta conversa'
      : callStatus[payload.status]
  return <div className={`card mcp-card ${payload.status}`}>
    <div className="card-heading">
      {payload.read_only ? <Eye size={16} /> : <Wrench size={16} />}
      <strong title={payload.tool}>{labelOf(payload.tool, payload.server)}</strong>
      <span className="mcp-server"><Plug size={12} /> {payload.server}</span>
    </div>
    {payload.why && <p className="card-summary">{payload.why}</p>}
    <ToolArguments value={payload.arguments as JsonRecord} />
    {payload.result && <ToolResult text={payload.result} failed={payload.status === 'error'} />}
    {asking ? <>
      <p className="mcp-warning"><ShieldCheck size={14} /> Esta ferramenta pode alterar dados em {payload.server}. Ela só roda se você aprovar.</p>
      <div className="card-actions">
        <button className="primary small" disabled={!!busy} onClick={() => void decide('approve')}><Check size={15} /> {busy === 'approve' ? 'Aprovando…' : 'Aprovar e rodar'}</button>
        <button className="secondary small" disabled={!!busy} onClick={() => void decide('approve', 'conversation')}>{busy === 'approve-conversation' ? 'Aprovando…' : 'Nesta conversa'}</button>
        {payload.recipient && <button className="secondary small" disabled={!!busy} onClick={() => {
          if (window.confirm(`Deixar ${payload.bot_name} usar esta ferramenta com ${payload.recipient} sem perguntar, com qualquer texto? Outros contatos continuam pedindo. Você tira a permissão em Perfil.`)) void decide('approve', 'recipient')
        }}>{busy === 'approve-recipient' ? 'Aprovando…' : `Sempre para ${payload.recipient}`}</button>}
        <button className="secondary small" disabled={!!busy} onClick={() => void decide('approve', 'bot')}>{busy === 'approve-bot' ? 'Aprovando…' : 'Sempre para este agente'}</button>
        <button className="secondary small" disabled={!!busy} onClick={() => void decide('reject')}>{busy === 'reject' ? 'Recusando…' : 'Recusar'}</button>
      </div>
    </> : <small role="status" className={`mcp-status ${payload.status}`}>{statusText}</small>}
  </div>
}

/** Cartão de instalação de MCP proposta pelo agente: só instala depois da aprovação. */
export function InstallMcpCard({ payload, approvalId, onChanged, report }: {
  payload: InstallMcpPayload; approvalId?: string | null; onChanged: () => void; report: (error: unknown) => void;
}) {
  const [busy, setBusy] = useState<'approve' | 'reject' | null>(null)
  const [token, setToken] = useState('')

  async function decide(decision: 'approve' | 'reject') {
    if (!approvalId) return
    setBusy(decision)
    try {
      await api.decide(approvalId, decision, undefined, undefined, decision === 'approve' ? token.trim() : undefined)
      onChanged()
    } catch (error) {
      report(error)
    } finally {
      setBusy(null)
    }
  }

  const asking = payload.status === 'review' && !!approvalId
  const labels: Record<InstallMcpPayload['status'], string> = {
    review: 'Esperando sua aprovação', done: 'Instalado', rejected: 'Recusado', error: 'Deu erro',
  }
  return <div className={`card mcp-card ${payload.status}`}>
    <div className="card-heading">
      <Plug size={16} />
      <strong>Instalar servidor MCP {payload.name}</strong>
      <span className="status-pill soon">novo servidor</span>
    </div>
    <p className="card-summary">{payload.why || 'O agente propõe conectar este servidor para usar as ferramentas dele.'}</p>
    <dl className="mcp-args">
      <div><dt>URL</dt><dd>{payload.url}</dd></div>
      <div><dt>Cabeçalho</dt><dd>{payload.token_header || 'Authorization'}</dd></div>
    </dl>
    {payload.result && <ToolResult text={payload.result} failed={payload.status === 'error'} />}
    {asking ? <>
      <label className="secret-field">Token, se o servidor exigir<input type="password" value={token} maxLength={4096} autoComplete="new-password" onChange={event => setToken(event.target.value)} />
        <small>Fica criptografado e não aparece no chat.</small></label>
      <p className="mcp-warning"><ShieldCheck size={14} /> Instalar conecta o servidor à sua conta. As ferramentas dele de leitura rodam direto; as que alteram algo pedem aprovação a cada uso.</p>
      <div className="card-actions">
        <button className="primary small" disabled={!!busy} onClick={() => void decide('approve')}><Check size={15} /> {busy === 'approve' ? 'Instalando…' : 'Aprovar e instalar'}</button>
        <button className="secondary small" disabled={!!busy} onClick={() => void decide('reject')}>{busy === 'reject' ? 'Recusando…' : 'Recusar'}</button>
      </div>
    </> : <small role="status" className={`mcp-status ${payload.status}`}>{labels[payload.status]}</small>}
  </div>
}

function ServerForm({ server, onSaved, onCancel }: {
  server?: McpServer; onSaved: (server: McpServer) => void; onCancel?: () => void;
}) {
  const [name, setName] = useState(server?.name ?? '')
  const [url, setUrl] = useState(server?.url ?? '')
  const [header, setHeader] = useState(server?.token_header ?? 'Authorization')
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const input = { name: name.trim(), url: url.trim(), token_header: header.trim() || 'Authorization', ...(token.trim() ? { token: token.trim() } : {}) }
      const saved = server ? await api.updateMcpServer(server.id, input) : await api.addMcpServer(input)
      setToken('')
      if (!server) { setName(''); setUrl('') }
      onSaved(saved)
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  return <form className="mcp-form" onSubmit={submit}>
    <div className="mcp-form-row">
      <label>Nome<input value={name} maxLength={40} required placeholder="Loja" onChange={event => setName(event.target.value)} /></label>
      <label className="grow">URL do servidor<input value={url} required type="url" placeholder="https://exemplo.com/mcp" onChange={event => setUrl(event.target.value)} /></label>
    </div>
    <div className="mcp-form-row">
      <label>Cabeçalho<input value={header} maxLength={41} onChange={event => setHeader(event.target.value)} /></label>
      <label className="grow">Token {server?.has_token && <small>(salvo; deixe vazio para manter)</small>}
        <input value={token} type="password" autoComplete="off" placeholder={server?.has_token ? '••••••••' : 'Opcional'} onChange={event => setToken(event.target.value)} /></label>
    </div>
    <p className="muted">Conexão MCP padrão (HTTP com sessão). Servidores com login OAuth — como os
      oficiais do Google — são conectados na tela Plugins; aqui cole a URL e, se ele pede, um token de acesso.</p>
    {error && <p className="form-error" role="alert">{error}</p>}
    <div className="mcp-form-actions">
      <button className="primary small" disabled={busy || !name.trim() || !url.trim()}>{busy ? 'Conectando…' : server ? 'Salvar e reconectar' : 'Conectar servidor'}</button>
      {onCancel && <button className="text-button" type="button" disabled={busy} onClick={onCancel}>Cancelar</button>}
    </div>
  </form>
}

function ServerRow({ server, onChanged, onRemoved }: {
  server: McpServer; onChanged: (server: McpServer) => void; onRemoved: () => void;
}) {
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

  async function act(kind: string, run: () => Promise<void>) {
    setBusy(kind)
    setError('')
    try {
      await run()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy('')
    }
  }

  const writes = server.tools.filter(tool => !tool.read_only).length
  return <li className="mcp-server-item">
    <div className="mcp-server-head">
      <span className="item-icon"><Plug size={18} /></span>
      <div className="item-body">
        <h2>{server.name} {server.last_error
          ? <span className="status-pill err">erro de conexão</span>
          : <span className="status-pill ok">conectado</span>}</h2>
        <p className="muted mcp-url">{server.url}</p>
        <p>{server.tools.length} {server.tools.length === 1 ? 'ferramenta' : 'ferramentas'}
          {writes > 0 && <> · {writes} {writes === 1 ? 'pede' : 'pedem'} aprovação</>}
          {' · '}{server.bot_ids.length ? `${server.bot_ids.length} ${server.bot_ids.length === 1 ? 'bot usa' : 'bots usam'}` : 'nenhum bot usa ainda'}</p>
        {server.last_error && <p className="form-error">{server.last_error}</p>}
      </div>
      <div className="mcp-server-actions">
        <button className="icon-button" title="Atualizar ferramentas" aria-label={`Atualizar ferramentas de ${server.name}`} disabled={!!busy}
          onClick={() => void act('sync', async () => onChanged(await api.syncMcpServer(server.id)))}><RefreshCw size={16} className={busy === 'sync' ? 'spin' : ''} /></button>
        <button className="icon-button" title="Editar" aria-label={`Editar ${server.name}`} disabled={!!busy} onClick={() => setEditing(value => !value)}><PencilLine size={16} /></button>
        <button className="icon-button" title="Remover" aria-label={`Remover ${server.name}`} disabled={!!busy}
          onClick={() => { if (window.confirm(`Remover ${server.name}? Os bots deixam de usar as ferramentas dele.`)) void act('delete', async () => { await api.deleteMcpServer(server.id); onRemoved() }) }}><Trash2 size={16} /></button>
      </div>
    </div>
    {error && <p className="form-error" role="alert">{error}</p>}
    {editing && <ServerForm server={server} onCancel={() => setEditing(false)} onSaved={saved => { setEditing(false); onChanged(saved) }} />}
    {server.tools.length > 0 && <ul className="mcp-tools">
      {server.tools.map(tool => <li key={tool.name} title={tool.description}>
        {tool.read_only ? <Eye size={13} /> : <Wrench size={13} />}
        <code>{tool.name}</code>
        <span className={`tag ${tool.read_only ? '' : 'warn'}`}>{tool.read_only ? 'leitura' : 'pede aprovação'}</span>
      </li>)}
    </ul>}
  </li>
}

/** Instalar MCP pedindo à ZaiZai em linguagem natural: ela propõe e você aprova no chat. */
function InstallBox() {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await api.send(`Instala um servidor MCP para mim: ${text.trim()}`, 'principal')
      window.location.href = '/?bot=principal'
    } catch (failure) {
      setError(errorMessage(failure))
      setBusy(false)
    }
  }

  return <form className="mcp-install-box" onSubmit={submit}>
    <div className="mcp-install-head"><Sparkles size={16} />
      <strong>Ou peça à ZaiZai</strong>
    </div>
    <p>Descreva o servidor (nome e URL), por exemplo: “instala o MCP da minha loja em https://…/mcp”.
      Ela monta a proposta e instala só depois que você aprovar no chat.</p>
    <div className="mcp-install-row">
      <input value={text} maxLength={500} disabled={busy}
        placeholder="Nome e URL do servidor MCP…" aria-label="Descrever o servidor MCP para a ZaiZai instalar"
        onChange={event => setText(event.target.value)} />
      <button className="secondary small" disabled={busy || !text.trim()}>
        <Sparkles size={15} /> {busy ? 'Enviando…' : 'Pedir à ZaiZai'}
      </button>
    </div>
    {error && <p className="form-error" role="alert">{error}</p>}
  </form>
}

/** Lista de servidores MCP da pessoa, na tela de Integrações. */
export function McpSection() {
  const [servers, setServers] = useState<McpServer[] | null>(null)
  const [error, setError] = useState('')
  const [adding, setAdding] = useState(false)

  const load = useCallback((signal?: AbortSignal) => api.mcpServers(signal)
    .then(list => { if (!signal?.aborted) setServers(list.filter(server => !server.app)) })
    .catch(failure => { if (!signal?.aborted) setError(errorMessage(failure)) }), [])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load])

  return <section className="mcp-section">
    <header className="mcp-section-head">
      <div>
        <h2>Servidores MCP</h2>
        <p className="page-intro">Conecte uma ferramenta que não está no catálogo, pelo endereço do servidor MCP dela. Leitura roda direto; o que altera algo pede sua aprovação no chat. Depois, ligue o servidor nas configurações de cada bot.</p>
      </div>
      {!adding && <button className="secondary small" onClick={() => setAdding(true)}><Plug size={15} /> Adicionar servidor</button>}
    </header>
    <InstallBox />
    {adding && <ServerForm onCancel={() => setAdding(false)} onSaved={saved => { setAdding(false); setServers(list => [...(list ?? []), saved]) }} />}
    {error ? <p className="form-error" role="alert">{error}</p>
      : servers === null ? <p className="loading" role="status">Carregando servidores…</p>
      : servers.length === 0 ? !adding && <p className="muted">Nenhum servidor MCP conectado.</p>
      : <ul className="item-list mcp-servers">{servers.map(server => <ServerRow key={server.id} server={server}
        onChanged={saved => setServers(list => list?.map(item => item.id === saved.id ? saved : item) ?? null)}
        onRemoved={() => setServers(list => list?.filter(item => item.id !== server.id) ?? null)} />)}</ul>}
  </section>
}

/** Escolha dos servidores MCP que um bot pode usar. Salva na hora. */
export function BotMcpPicker({ botId, botName }: { botId: string; botName: string }) {
  const [servers, setServers] = useState<McpServer[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    api.mcpServers(controller.signal)
      .then(list => { if (!controller.signal.aborted) setServers(list) })
      .catch(failure => { if (!controller.signal.aborted) setError(errorMessage(failure)) })
    return () => controller.abort()
  }, [])

  async function toggle(server: McpServer, on: boolean) {
    if (!servers) return
    const before = servers
    const linked = (item: McpServer, value: boolean) => ({
      ...item, bot_ids: value ? [...item.bot_ids.filter(id => id !== botId), botId] : item.bot_ids.filter(id => id !== botId),
    })
    // Marca na hora; se o servidor recusar, volta como estava.
    const next = servers.map(item => item.id === server.id ? linked(item, on) : item)
    setServers(next)
    setBusy(true)
    setError('')
    try {
      const saved = await api.setBotMcp(botId, next.filter(item => !item.app && item.bot_ids.includes(botId)).map(item => item.id))
      setServers(current => current?.map(item => item.app ? item : linked(item, saved.server_ids.includes(item.id))) ?? null)
    } catch (failure) {
      setServers(before)
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  // As ferramentas do catálogo aparecem na lista de cima; aqui ficam só os servidores adicionados à mão.
  const manual = servers?.filter(server => !server.app) ?? []
  if (!manual.length) return error ? <p className="form-error" role="alert">{error}</p> : null
  return <section className="settings-block"><h3>Servidores MCP</h3>
    <ul className="settings-list">{manual.map(server => <li key={server.id}><label className="plugin-switch-row">
      <span className="settings-row-text"><strong>{server.name}</strong><small>{server.tools.length} ferramentas</small></span>
      <input type="checkbox" className="plugin-switch" disabled={busy} checked={server.bot_ids.includes(botId)} aria-label={`Permitir ${server.name} para ${botName}`}
        onChange={event => void toggle(server, event.target.checked)} />
    </label></li>)}</ul>
    {error && <p className="form-error" role="alert">{error}</p>}
  </section>
}
