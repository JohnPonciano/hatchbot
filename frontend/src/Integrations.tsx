import { Blocks, Cable, Check, Cpu, KeyRound, List, Monitor, ShieldCheck } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError, errorMessage } from './api'
import type { IntegrationInput, IntegrationProvider, IntegrationStatus, User } from './api'
import { DesktopMachinesSection } from './DesktopMachines'
import { McpSection } from './Mcp'
import { PluginsSection } from './Plugins'

type LocalSource = 'server' | 'docker' | 'lan'

function localSource(endpoint: string): LocalSource {
  if (endpoint === 'docker') return 'docker'
  return endpoint ? 'lan' : 'server'
}

const providers: { id: IntegrationProvider; label: string; keyPage?: string; local?: boolean; site?: string }[] = [
  { id: 'openai', label: 'OpenAI', keyPage: 'https://platform.openai.com/api-keys' },
  { id: 'gemini', label: 'Google Gemini', keyPage: 'https://aistudio.google.com/apikey' },
  { id: 'anthropic', label: 'Claude', keyPage: 'https://platform.claude.com/settings/keys' },
  { id: 'xai', label: 'Grok', keyPage: 'https://console.x.ai/' },
  { id: 'ollama', label: 'Ollama (local)', local: true, site: 'https://ollama.com/download' },
  { id: 'lmstudio', label: 'LM Studio (local)', local: true, site: 'https://lmstudio.ai/' },
  { id: 'mock', label: 'Modo mock' },
  { id: 'server', label: 'Padrão do servidor' },
]

type Operation = 'models' | 'test' | 'save'

/** Modelos opcionais dos níveis Rápido e Avançado; o campo Modelo vale para o Equilibrado. */
function TierModels({ models, fast, advanced, busy, setFast, setAdvanced }: {
  models: string[]; fast: string; advanced: string; busy: boolean;
  setFast: (value: string) => void; setAdvanced: (value: string) => void;
}) {
  return <details className="tier-models" open={Boolean(fast || advanced)}>
    <summary>Modelos por nível (opcional)</summary>
    <p className="integration-help">O campo Modelo vale para o nível Equilibrado. Escolha um modelo mais barato para os bots no Rápido e um mais forte para os bots no Avançado. Em branco, todos usam o Modelo.</p>
    <label>Modelo do nível Rápido
      <input list={models.length ? 'integration-models' : undefined} value={fast} maxLength={160} disabled={busy}
        placeholder="Ex.: o modelo mini ou flash do provedor" onChange={event => setFast(event.target.value)} />
    </label>
    <label>Modelo do nível Avançado
      <input list={models.length ? 'integration-models' : undefined} value={advanced} maxLength={160} disabled={busy}
        placeholder="Ex.: o modelo mais forte do provedor" onChange={event => setAdvanced(event.target.value)} />
    </label>
  </details>
}

function IntegrationForm({ initial, onExpired, allowExternal }: {
  initial: IntegrationStatus; onExpired: () => void; allowExternal: boolean;
}) {
  const [active, setActive] = useState(initial)
  const [provider, setProvider] = useState(initial.provider)
  const [model, setModel] = useState(initial.model)
  const [fast, setFast] = useState(initial.model_fast)
  const [advanced, setAdvanced] = useState(initial.model_advanced)
  const [key, setKey] = useState('')
  const [source, setSource] = useState(() => localSource(initial.local_endpoint))
  const [endpoint, setEndpoint] = useState(() => localSource(initial.local_endpoint) === 'lan' ? initial.local_endpoint : '')
  const [clearKey, setClearKey] = useState(false)
  const [models, setModels] = useState<string[]>([])
  const [busy, setBusy] = useState<Operation>()
  const [success, setSuccess] = useState('')
  const [error, setError] = useState('')

  const current = providers.find(option => option.id === provider)
  const currentName = providers.find(option => option.id === active.provider)?.label
  const native = Boolean(current?.keyPage)
  const local = Boolean(current?.local)
  const remoteLocal = local && source === 'lan'
  const hasStoredKey = active.has_key && active.provider === provider
    && (!local || (remoteLocal && active.local_endpoint === endpoint.trim()))
  const canList = local ? (!remoteLocal || Boolean(endpoint.trim()))
    : (allowExternal && native && Boolean(key.trim() || hasStoredKey))
  const complete = local ? canList && Boolean(model.trim()) : !native || (canList && Boolean(model.trim()))

  function changeProvider(value: string) {
    const option = providers.find(item => item.id === value)
    if (!option) return
    setProvider(option.id)
    setModel(option.id === active.provider ? active.model : '')
    setFast(option.id === active.provider ? active.model_fast : '')
    setAdvanced(option.id === active.provider ? active.model_advanced : '')
    const savedEndpoint = option.id === active.provider ? active.local_endpoint : ''
    setSource(localSource(savedEndpoint))
    setEndpoint(localSource(savedEndpoint) === 'lan' ? savedEndpoint : '')
    resetLocalFields()
  }

  function resetLocalFields() {
    setKey('')
    setClearKey(false)
    setModels([])
    setSuccess('')
    setError('')
  }

  async function run(operation: Operation) {
    setBusy(operation)
    setSuccess('')
    setError('')
    const input: IntegrationInput = { provider }
    if ((local || native) && operation !== 'models') {
      input.model = model.trim()
      if (operation === 'save') {
        input.model_fast = fast.trim()
        input.model_advanced = advanced.trim()
      }
    }
    if (local && source !== 'server') input.local_endpoint = source === 'docker' ? 'docker' : endpoint.trim()
    if ((native || remoteLocal) && key.trim()) input.api_key = key.trim()
    if (remoteLocal && clearKey) input.clear_api_key = true
    try {
      if (operation === 'models') {
        const catalog = await api.integrationModels(input)
        setModels(catalog)
        setSuccess(catalog.length ? 'Catálogo carregado. Escolha um modelo no campo abaixo.' : local
          ? 'Conexão ok. Instale ou carregue um modelo no provedor e busque de novo.'
          : 'O provedor retornou um catálogo vazio. Você pode informar o ID do modelo.')
      } else if (operation === 'test') {
        await api.testIntegration(input)
        setSuccess('Conexão aprovada. O modelo respondeu a uma mensagem de teste.')
      } else {
        const saved = await api.saveIntegration(input)
        setActive(saved)
        setModel(saved.model)
        setFast(saved.model_fast)
        setAdvanced(saved.model_advanced)
        setSource(localSource(saved.local_endpoint))
        setEndpoint(localSource(saved.local_endpoint) === 'lan' ? saved.local_endpoint : '')
        setKey('')
        setClearKey(false)
        setSuccess('Provedor ativado para as próximas mensagens do chat.')
      }
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(errorMessage(failure))
    } finally {
      setBusy(undefined)
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (complete && !busy) void run('save')
  }

  return <div className="integration-layout">
    <form className="bot-editor integration-form login-form" onSubmit={submit} autoComplete="off">
      <label>Provedor<select value={provider} onChange={event => changeProvider(event.target.value)} disabled={!!busy}>
        {providers.map(option => <option value={option.id} key={option.id}
          disabled={!allowExternal && !!option.keyPage}>{option.label}</option>)}
      </select></label>
      {!allowExternal && <p className="integration-help">O administrador desligou as APIs externas. Você pode usar o modo mock ou uma IA local.</p>}
      {local && <>
        <label>Onde está rodando?
          <select value={source} disabled={!!busy} onChange={event => {
            setSource(event.target.value as LocalSource)
            resetLocalFields()
          }}>
            <option value="server">Configuração do servidor</option>
            {provider === 'ollama' && <option value="docker">Ollama no Docker do ZaiZai</option>}
            <option value="lan">Outro computador na rede</option>
          </select>
        </label>
        {source === 'docker' && <p className="integration-help">O serviço Ollama precisa estar ligado no mesmo projeto Docker Compose do ZaiZai.</p>}
        {remoteLocal && <>
          <label>Endereço da API
            <input type="url" value={endpoint} maxLength={255} disabled={!!busy}
              placeholder={provider === 'ollama' ? 'http://192.168.1.50:11434/v1' : 'http://192.168.1.50:1234/v1'}
              onChange={event => { setEndpoint(event.target.value); resetLocalFields() }} />
          </label>
          <p className="integration-help">Use o IP do computador que roda o modelo. O IP precisa estar em LOCAL_LLM_ALLOWED_HOSTS no servidor do ZaiZai.</p>
          <label>Chave da API (opcional)
            <input type="password" value={key} maxLength={4096} disabled={!!busy} autoComplete="off"
              placeholder={hasStoredKey && !clearKey ? 'Chave salva · digite para substituir' : 'Preencha se o servidor exigir autenticação'}
              onChange={event => { setKey(event.target.value); setClearKey(false); setModels([]); setSuccess(''); setError('') }} />
          </label>
          {hasStoredKey && <button className="text-button" type="button" disabled={!!busy}
            onClick={() => { setClearKey(value => !value); setKey(''); setModels([]); setSuccess(''); setError('') }}>
            {clearKey ? 'Manter chave salva' : 'Remover chave salva'}
          </button>}
        </>}
        <div className="integration-key-actions">
          <a href={current?.site} target="_blank" rel="noreferrer"><Cpu size={15} /> Baixar {current?.label.replace(' (local)', '')}</a>
          <button className="secondary" type="button" disabled={!!busy || !canList} onClick={() => void run('models')}>
            <List size={15} />{busy === 'models' ? 'Buscando modelos…' : 'Buscar modelos instalados'}
          </button>
        </div>
        <label>Modelo
          <input list={models.length ? 'integration-models' : undefined} value={model} maxLength={160} disabled={!!busy}
            placeholder={provider === 'ollama' ? 'Ex.: llama3.2 ou qwen2.5:7b' : 'Modelo carregado no LM Studio'}
            onChange={event => { setModel(event.target.value); setSuccess(''); setError('') }} />
        </label>
        <datalist id="integration-models">{models.map(id => <option key={id} value={id} />)}</datalist>
        <TierModels models={models} fast={fast} advanced={advanced} busy={!!busy} setFast={setFast} setAdvanced={setAdvanced} />
        <p className="integration-help">As mensagens vão para o servidor local escolhido.</p>
      </>}
      {native && allowExternal ? <>
        <div>
          <label>Chave da API
            <input type="password" value={key} maxLength={4096} autoComplete="off" disabled={!!busy}
              placeholder={hasStoredKey ? 'Chave salva · digite para substituir' : 'Cole a chave do provedor'}
              onChange={event => { setKey(event.target.value); setSuccess(''); setError(''); setModels([]) }} />
          </label>
          <div className="integration-key-actions">
            <a href={current?.keyPage} target="_blank" rel="noreferrer"><KeyRound size={15} /> Obter chave</a>
            <button className="secondary" type="button" disabled={!!busy || !canList} onClick={() => void run('models')}>
              <List size={15} />{busy === 'models' ? 'Buscando modelos…' : 'Buscar modelos'}
            </button>
          </div>
        </div>
        <label>Modelo
          <input list={models.length ? 'integration-models' : undefined} value={model} maxLength={160} disabled={!!busy}
            placeholder="Escolha um modelo ou informe o ID" onChange={event => { setModel(event.target.value); setSuccess(''); setError('') }} />
        </label>
        <datalist id="integration-models">{models.map(id => <option key={id} value={id} />)}</datalist>
        <TierModels models={models} fast={fast} advanced={advanced} busy={!!busy} setFast={setFast} setAdvanced={setAdvanced} />
        <p className="integration-help">As próximas mensagens e o contexto recente do chat serão enviados ao provedor ativo.</p>
      </> : allowExternal && !local && <p className="integration-help">{provider === 'mock'
        ? 'Use o ZaiZai com respostas de demonstração e dados locais.'
        : 'Use o provedor definido na configuração do servidor. O padrão é modo mock.'}</p>}
      {active.has_key && provider !== active.provider && <p className="integration-help">Salvar esta configuração remove a chave do provedor anterior.</p>}
      {error && <div className="feedback" role="alert">{error}</div>}
      {success && <p className="integration-success" role="status"><Check size={16} />{success}</p>}
      <div className="integration-actions">
        <button className="secondary" type="button" disabled={!!busy || !complete || (!allowExternal && provider !== 'mock' && !local)} onClick={() => void run('test')}>
          <Cable size={16} />{busy === 'test' ? 'Testando…' : 'Testar conexão'}
        </button>
        <button className="primary" disabled={!!busy || !complete}>
          <Check size={16} />{busy === 'save' ? 'Salvando…' : 'Salvar e ativar'}
        </button>
      </div>
    </form>
    <aside className="integration-status" aria-label="Conexão ativa">
      <span className="empty-icon"><ShieldCheck size={21} /></span>
      <h2>Configuração ativa</h2>
      <p>{currentName}</p>
      {active.local_endpoint && <p className="integration-help">
        {active.local_endpoint === 'docker' ? 'Docker do ZaiZai' : active.local_endpoint}
      </p>}
      {active.model && <p className="integration-model">{active.model}</p>}
      {(active.model_fast || active.model_advanced) && <p className="integration-help">
        {active.model_fast && <>Rápido: {active.model_fast}<br /></>}
        {active.model_advanced && <>Avançado: {active.model_advanced}</>}
      </p>}
      {active.has_key && <p className="integration-help"><KeyRound size={14} /> Chave salva no servidor</p>}
    </aside>
  </div>
}

const FAILURES: Record<string, string> = {
  denied: 'Você cancelou a conexão na tela do Google. Tente de novo quando quiser.',
  session: 'Sua sessão expirou no meio da conexão. Entre de novo no ZaiZai e conecte outra vez.',
  expired: 'A autorização expirou antes de concluir. Toque em Conectar para começar de novo.',
  scopes: 'O Google não concedeu as permissões pedidas. Na tela do Google, aceite as permissões dos serviços que você quer usar e tente de novo.',
  disabled: 'As integrações externas estão desligadas nesta empresa. Um administrador precisa ligá-las.',
  exchange: 'O Google recusou a troca do código de autorização. Tente conectar novamente; se persistir, peça ao administrador para conferir o GOOGLE_REDIRECT_URI no Google Cloud.',
  'app-denied': 'Você cancelou a conexão na tela do serviço. Tente de novo quando quiser.',
  app: 'O serviço não concluiu a conexão. Tente de novo em alguns minutos.',
}

const tabs = [
  { id: 'tools', label: 'Ferramentas', icon: Blocks },
  { id: 'model', label: 'Modelo de IA', icon: Cpu },
  { id: 'machines', label: 'Computadores', icon: Monitor },
  { id: 'advanced', label: 'Avançado', icon: Cable },
] as const

export function IntegrationsView({ onExpired, googleReturn, googleReason, browse }: { onExpired: () => void; browse: (target: { id: string; app: string }) => void; googleReturn: string | null; googleReason?: string | null }) {
  const [tab, setTab] = useState<typeof tabs[number]['id']>('tools')
  const [active, setActive] = useState<IntegrationStatus | null>(null)
  const [me, setMe] = useState<User | null>(null)
  const allowExternal = me?.allow_external_ai ?? null
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    void Promise.all([api.integration(controller.signal), api.me(controller.signal)])
      .then(([result, user]) => {
        if (!controller.signal.aborted) {
          setActive(result)
          setMe(user)
        }
      })
      .catch(failure => {
        if (controller.signal.aborted) return
        if (failure instanceof ApiError && failure.status === 401) onExpired()
        else setError(errorMessage(failure))
      })
    return () => controller.abort()
  }, [retry, onExpired])

  return <section className="list-page marketplace integrations">
    <div className="marketplace-heading"><div>
      <h1>Integrações</h1>
      <p className="page-intro">Conecte suas ferramentas com um toque e escolha quais bots podem usar cada uma.</p>
    </div></div>
    <div className="marketplace-tabs marketplace-shelves" role="group" aria-label="Seções de Integrações">
      {tabs.map(({ id, label, icon: Icon }) => <button key={id} type="button" className="secondary" aria-pressed={tab === id} onClick={() => setTab(id)}><Icon size={15} /> {label}</button>)}
    </div>
    {error && <div className="feedback" role="alert">{error}<button className="text-button" onClick={() => {
      setError('')
      setRetry(value => value + 1)
    }}>Tentar novamente</button></div>}
    {tab === 'tools' && <>
      {googleReturn === 'failed' && <p className="feedback" role="alert">{(googleReason && FAILURES[googleReason]) || 'Não foi possível concluir a conexão. Tente de novo.'}</p>}
      <PluginsSection admin={me?.role === 'admin'} allowExternal={allowExternal !== false} returned={googleReturn === 'connected'} browse={browse} />
    </>}
    {tab === 'model' && <>
      <p className="page-intro">Escolha qual API de IA responde no chat e nos seus bots.</p>
      {active ? <IntegrationForm initial={active} onExpired={onExpired} allowExternal={!!allowExternal} />
        : !error && <p className="loading" role="status">Carregando modelo…</p>}
    </>}
    {tab === 'machines' && <DesktopMachinesSection />}
    {tab === 'advanced' && <McpSection />}
  </section>
}
