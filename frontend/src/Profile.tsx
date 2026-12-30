import { VaultPanel } from './SiteLogins'
import { Brain, Check, KeyRound, LogOut, ShieldCheck, Sunrise, Trash2, UserRound } from 'lucide-react'
import { useEffect, useState } from 'react'
import { ImportMemory } from './ImportMemory'
import { NoticeSettings } from './NoticeSettings'
import type { FormEvent } from 'react'
import { api, ApiError, errorMessage } from './api'
import type { ApprovalRule, BotMemory, User } from './api'

const MIN_PASSWORD = 12

/** Senha atual, nova e confirmação. Usado no perfil e na troca obrigatória. */
function PasswordForm({ temporary, onChanged, onExpired }: {
  temporary: boolean; onChanged: () => void; onExpired: () => void;
}) {
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const mismatch = confirm.length > 0 && confirm !== next

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (next !== confirm) return
    setBusy(true)
    setError('')
    try {
      await api.changePassword(current, next)
      setCurrent('')
      setNext('')
      setConfirm('')
      onChanged()
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  return <form className="login-form" onSubmit={event => void submit(event)}>
    <label>{temporary ? 'Senha temporária' : 'Senha atual'}
      <input type="password" autoComplete="current-password" value={current} maxLength={256} required
        onChange={event => setCurrent(event.target.value)} /></label>
    <label>Nova senha
      <input type="password" autoComplete="new-password" value={next} minLength={MIN_PASSWORD} maxLength={256} required
        onChange={event => setNext(event.target.value)} /></label>
    <label>Repita a nova senha
      <input type="password" autoComplete="new-password" value={confirm} minLength={MIN_PASSWORD} maxLength={256} required
        aria-invalid={mismatch} onChange={event => setConfirm(event.target.value)} /></label>
    <p className="muted">Use pelo menos {MIN_PASSWORD} caracteres.{!temporary && ' Os outros aparelhos conectados saem da conta.'}</p>
    {mismatch && <p className="feedback" role="alert">As duas senhas novas não são iguais.</p>}
    {error && <p className="feedback" role="alert">{error}</p>}
    <button className="primary" disabled={busy || mismatch || next.length < MIN_PASSWORD}>
      <KeyRound size={16} /> {busy ? 'Salvando…' : temporary ? 'Criar senha e entrar' : 'Trocar senha'}
    </button>
  </form>
}

/** Entrou com a senha temporária do administrador: cria a própria antes de usar o app. */
export function PasswordGate({ user, onDone, onLogout }: {
  user: User; onDone: (user: User) => void; onLogout: () => void;
}) {
  return <main className="login-shell"><section className="login-card">
    <div className="login-heading">
      <h1>Crie a sua senha</h1>
      <p>{user.email} · {user.company}. Você entrou com uma senha temporária: escolha uma nova para continuar.</p>
    </div>
    <PasswordForm temporary onExpired={onLogout}
      onChanged={() => onDone({ ...user, must_change_password: false })} />
    <button className="text-button" type="button" onClick={() => void api.logout().finally(onLogout)}>
      <LogOut size={15} /> Sair
    </button>
  </section></main>
}

const CONTEXT_PRESETS = [
  { label: 'Padrão', history_limit: 80, history_chars: 48_000 },
  { label: 'Grande', history_limit: 160, history_chars: 96_000 },
  { label: 'Enorme', history_limit: 300, history_chars: 240_000 },
]

/** Documentos editáveis da pessoa: como os agentes devem trabalhar e o que devem lembrar sempre. */
function AgentDocsPanel({ readOnly, onExpired }: { readOnly: boolean; onExpired: () => void }) {
  const [agents, setAgents] = useState('')
  const [memoryDoc, setMemoryDoc] = useState('')
  const [historyLimit, setHistoryLimit] = useState(80)
  const [historyChars, setHistoryChars] = useState(48_000)
  const [loaded, setLoaded] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    api.agentDocs(controller.signal).then(docs => {
      if (controller.signal.aborted) return
      setAgents(docs.agents)
      setMemoryDoc(docs.memory)
      setHistoryLimit(docs.history_limit)
      setHistoryChars(docs.history_chars)
      setLoaded(true)
    }).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(errorMessage(failure))
    })
    return () => controller.abort()
  }, [onExpired])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setSaved(false)
    try {
      const docs = await api.updateAgentDocs({
        agents, memory: memoryDoc, history_limit: historyLimit, history_chars: historyChars,
      })
      setAgents(docs.agents)
      setMemoryDoc(docs.memory)
      setHistoryLimit(docs.history_limit)
      setHistoryChars(docs.history_chars)
      setSaved(true)
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  const numbersValid = historyLimit >= 20 && historyLimit <= 400
    && historyChars >= 8_000 && historyChars <= 400_000
  return <form className="bot-editor agent-docs-panel" onSubmit={submit}>
    <h2><Brain size={18} /> O que todos os bots sabem</h2>
    <p className="muted">Estes dois textos valem em todas as suas conversas, com todos os bots.
      O que eles aprendem sozinhos fica em outra lista, mais abaixo.</p>
    <label>Instruções para todos os bots
      <textarea value={agents} rows={7} maxLength={20_000} disabled={readOnly || !loaded}
        placeholder={'Ex.: Responda sempre em português direto ao ponto. Antes de propor compra ou envio, confirme preço e prazo. Nunca prometa desconto.'}
        onChange={event => { setAgents(event.target.value); setSaved(false) }} />
      <small>{agents.length}/20000</small>
    </label>
    <label>O que eles devem lembrar sobre você
      <textarea value={memoryDoc} rows={7} maxLength={20_000} disabled={readOnly || !loaded}
        placeholder={'Ex.: Minha loja abre de seg. a sáb., 9h–18h. Meu cliente mais importante é a Carla (pedidos acima de R$ 5 mil). Prefiro Pix.'}
        onChange={event => { setMemoryDoc(event.target.value); setSaved(false) }} />
      <small>{memoryDoc.length}/20000</small>
    </label>
    <fieldset className="plugin-bots">
      <legend>Quanto da conversa os bots releem</legend>
      <div className="memory-presets">
        {CONTEXT_PRESETS.map(preset => <button key={preset.label} type="button" className="secondary small"
          disabled={readOnly || !loaded}
          onClick={() => { setHistoryLimit(preset.history_limit); setHistoryChars(preset.history_chars); setSaved(false) }}>
          {preset.label} · {preset.history_limit} mensagens
        </button>)}
      </div>
      <label>Mensagens recentes
        <input type="number" min={20} max={400} step={10} value={historyLimit} disabled={readOnly || !loaded}
          onChange={event => { setHistoryLimit(Number(event.target.value)); setSaved(false) }} />
      </label>
      <label>Caracteres no total
        <input type="number" min={8000} max={400000} step={8000} value={historyChars} disabled={readOnly || !loaded}
          onChange={event => { setHistoryChars(Number(event.target.value)); setSaved(false) }} />
      </label>
      <small className="muted">Quanto maior, mais eles lembram da conversa e mais créditos cada resposta pode gastar. O medidor no chat mostra o uso.</small>
    </fieldset>
    {error && <div className="feedback" role="alert">{error}</div>}
    {saved && <p className="integration-success" role="status"><Check size={16} /> Salvo. Vale já na próxima mensagem.</p>}
    <button className="primary" disabled={busy || readOnly || !loaded || !numbersValid}>
      {busy ? 'Salvando…' : 'Salvar'}
    </button>
  </form>
}

/** Tela Perfil: nome e senha da pessoa. */
/** O que os bots lembram da pessoa: dá para apagar um item ou tudo. */
function MemoryPanel({ readOnly, onExpired }: { readOnly: boolean; onExpired: () => void }) {
  const [items, setItems] = useState<BotMemory[] | null>(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    api.memories(controller.signal).then(setItems).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(errorMessage(failure))
    })
    return () => controller.abort()
  }, [onExpired])

  async function remove(id: string | null) {
    if (id === null && !window.confirm('Apagar tudo o que os bots lembram de você?')) return
    setBusy(id ?? 'all')
    setError('')
    try {
      if (id) await api.forgetMemory(id)
      else await api.forgetAllMemories()
      setItems(current => id ? current?.filter(item => item.id !== id) ?? null : [])
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(errorMessage(failure))
    } finally {
      setBusy('')
    }
  }

  return <div className="bot-editor memory-panel">
    <h2><Brain size={18} /> O que os bots lembram</h2>
    <p className="muted">Quando você conta algo que vale para as próximas conversas (horários, preferências,
      clientes importantes), os bots guardam aqui. Peça no chat “lembra que…” ou “esquece…”.</p>
    {error && <div className="feedback" role="alert">{error}</div>}
    {items === null ? !error && <p className="muted loading">Carregando…</p>
      : items.length === 0 ? <p className="muted">Nada guardado ainda.</p>
      : <>
        <ul className="memory-list">
          {items.map(item => <li key={item.id}>
            <span>{item.content}<small>{item.saved_by} · {new Date(item.created_at).toLocaleDateString('pt-BR')}{item.status === 'pending' ? ' · aguardando sua confirmação no chat' : ''}</small></span>
            {!readOnly && <button className="secondary small" aria-label={`Esquecer: ${item.content}`} disabled={!!busy}
              onClick={() => void remove(item.id)}><Trash2 size={14} /> {busy === item.id ? 'Apagando…' : 'Esquecer'}</button>}
          </li>)}
        </ul>
        {!readOnly && <button className="secondary small" disabled={!!busy} onClick={() => void remove(null)}>
          {busy === 'all' ? 'Apagando…' : 'Apagar tudo'}</button>}
      </>}
    {!readOnly && <ImportMemory onSaved={() => void api.memories().then(setItems).catch(() => undefined)} />}
  </div>
}

/** Briefing matinal consolidado (Chief of Staff) na conversa principal. */
function BriefingPanel({ readOnly, onExpired }: { readOnly: boolean; onExpired: () => void }) {
  const [enabled, setEnabled] = useState<boolean | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    api.briefing(controller.signal).then(result => setEnabled(result.enabled)).catch((failure: unknown) => {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
    })
    return () => controller.abort()
  }, [onExpired])

  async function toggle(on: boolean) {
    setBusy(true)
    setError('')
    try {
      const result = await api.setBriefing(on)
      setEnabled(result.enabled)
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  if (enabled === null) return null
  return <div className="bot-editor">
    <h2><Sunrise size={18} /> Briefing da manhã</h2>
    <p className="muted">Segunda a sexta às 8h, um resumo só na conversa principal: agenda de hoje,
      e-mails não lidos, tarefas e o que os bots fizeram durante a noite.</p>
    <label className="plugin-switch-row">
      <span>{enabled ? 'Briefing ligado' : 'Briefing desligado'}</span>
      <input type="checkbox" className="plugin-switch" checked={enabled} disabled={readOnly || busy}
        aria-label="Briefing da manhã" onChange={event => void toggle(event.target.checked)} />
    </label>
    {error && <div className="feedback" role="alert">{error}</div>}
  </div>
}

/** Permissões salvas nos cartões de aprovação: a ferramenta roda sem perguntar de novo. */
function ApprovalRulesPanel({ readOnly, onExpired }: { readOnly: boolean; onExpired: () => void }) {
  const [items, setItems] = useState<ApprovalRule[] | null>(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    api.approvalRules(controller.signal).then(setItems).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(errorMessage(failure))
    })
    return () => controller.abort()
  }, [onExpired])

  async function remove(id: string) {
    setBusy(id)
    setError('')
    try {
      await api.deleteApprovalRule(id)
      setItems(current => current?.filter(item => item.id !== id) ?? null)
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(errorMessage(failure))
    } finally {
      setBusy('')
    }
  }

  return <div className="bot-editor memory-panel">
    <h2><ShieldCheck size={18} /> Aprovações automáticas</h2>
    <p className="muted">Quando você aprova um cartão com “Nesta conversa”, “Sempre para este agente” ou “Sempre para” um contato, a
      ferramenta passa a rodar sem perguntar de novo naquele escopo. Remova quando quiser: o agente volta a pedir.</p>
    {error && <div className="feedback" role="alert">{error}</div>}
    {items === null ? !error && <p className="muted loading">Carregando…</p>
      : items.length === 0 ? <p className="muted">Nenhuma permissão salva.</p>
      : <ul className="memory-list">
        {items.map(item => <li key={item.id}>
          <span>{item.server_label} · {item.tool}<small>{item.scope === 'recipient' ? `${item.bot_name}, sempre para ${item.recipient}` : item.scope === 'bot'
            ? `Sempre para ${item.bot_name}` : `Nesta conversa (${item.bot_name})`} · {new Date(item.created_at).toLocaleDateString('pt-BR')}</small></span>
          {!readOnly && <button className="secondary small" aria-label={`Remover permissão: ${item.tool}`} disabled={!!busy}
            onClick={() => void remove(item.id)}><Trash2 size={14} /> {busy === item.id ? 'Removendo…' : 'Remover'}</button>}
        </li>)}
      </ul>}
  </div>
}

export function ProfileView({ user, onUser, onExpired }: {
  user: User; onUser: (user: User) => void; onExpired: () => void;
}) {
  const [name, setName] = useState(user.name)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const support = !!user.impersonated_by

  async function saveName(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setMessage('')
    try {
      onUser(await api.updateProfile(name.trim()))
      setMessage('Nome salvo.')
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  return <section className="list-page admin-page">
    <h1>Perfil</h1>
    <p className="page-intro">{user.email} · {user.company}</p>
    {support && <p className="feedback" role="status">No modo suporte o perfil de {user.name} fica só para leitura.</p>}
    {message && <p className="integration-success" role="status">{message}</p>}
    {error && <div className="feedback" role="alert">{error}</div>}
    <div className="admin-top">
      <form className="bot-editor login-form" onSubmit={event => void saveName(event)}>
        <h2><UserRound size={18} /> Seu nome</h2>
        <label>Nome<input autoComplete="name" value={name} maxLength={80} required disabled={support}
          onChange={event => setName(event.target.value)} /></label>
        <p className="muted">É como os bots e a sua equipe te chamam. O e-mail de acesso não muda.</p>
        <button className="primary" disabled={busy || support || !name.trim() || name.trim() === user.name}>
          {busy ? 'Salvando…' : 'Salvar nome'}
        </button>
      </form>
      <div className="bot-editor">
        <h2><KeyRound size={18} /> Senha</h2>
        {support ? <p className="muted">Indisponível no modo suporte.</p>
          : <PasswordForm temporary={false} onExpired={onExpired}
            onChanged={() => { setError(''); setMessage('Senha trocada. Os outros aparelhos saíram da conta.') }} />}
      </div>
    </div>
    {!support && <VaultPanel />}
    <AgentDocsPanel readOnly={support} onExpired={onExpired} />
    <MemoryPanel readOnly={support} onExpired={onExpired} />
    <ApprovalRulesPanel readOnly={support} onExpired={onExpired} />
    <NoticeSettings readOnly={support} />
    <BriefingPanel readOnly={support} onExpired={onExpired} />
  </section>
}
