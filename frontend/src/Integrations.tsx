import { Cable, Check, Cpu, KeyRound, List, ShieldCheck } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError, errorMessage } from './api'
import type { IntegrationInput, IntegrationProvider, IntegrationStatus } from './api'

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
  const [models, setModels] = useState<string[]>([])
  const [busy, setBusy] = useState<Operation>()
  const [success, setSuccess] = useState('')
  const [error, setError] = useState('')

  const current = providers.find(option => option.id === provider)
  const currentName = providers.find(option => option.id === active.provider)?.label
  const native = Boolean(current?.keyPage)
  const local = Boolean(current?.local)
  const hasStoredKey = active.has_key && active.provider === provider
  const canList = local || (allowExternal && native && Boolean(key.trim() || hasStoredKey))
  const complete = local ? Boolean(model.trim()) : !native || (canList && Boolean(model.trim()))

  function changeProvider(value: string) {
    const option = providers.find(item => item.id === value)
    if (!option) return
    setProvider(option.id)
    setModel(option.id === active.provider ? active.model : '')
    setFast(option.id === active.provider ? active.model_fast : '')
    setAdvanced(option.id === active.provider ? active.model_advanced : '')
    setKey('')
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
    if (native && key.trim()) input.api_key = key.trim()
    try {
      if (operation === 'models') {
        const catalog = await api.integrationModels(input)
        setModels(catalog)
        setSuccess(catalog.length ? 'Catálogo carregado. Escolha um modelo no campo abaixo.' : 'O provedor retornou um catálogo vazio. Você pode informar o ID do modelo.')
      } else if (operation === 'test') {
        await api.testIntegration(input)
        setSuccess('Conexão aprovada. O modelo respondeu a uma mensagem de teste.')
      } else {
        const saved = await api.saveIntegration(input)
        setActive(saved)
        setModel(saved.model)
        setFast(saved.model_fast)
        setAdvanced(saved.model_advanced)
        setKey('')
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
        <div className="integration-key-actions">
          <a href={current?.site} target="_blank" rel="noreferrer"><Cpu size={15} /> Baixar {current?.label.replace(' (local)', '')}</a>
          <button className="secondary" type="button" disabled={!!busy} onClick={() => void run('models')}>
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
        <p className="integration-help">Roda na máquina da empresa: as mensagens não saem para nenhuma API externa e não precisa de chave. Modelos pequenos podem demorar e errar mais nas ações; para o fluxo completo, prefira modelos de 7B ou maiores.</p>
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
      {active.model && <p className="integration-model">{active.model}</p>}
      {(active.model_fast || active.model_advanced) && <p className="integration-help">
        {active.model_fast && <>Rápido: {active.model_fast}<br /></>}
        {active.model_advanced && <>Avançado: {active.model_advanced}</>}
      </p>}
      {active.has_key && <p className="integration-help"><KeyRound size={14} /> Chave salva no servidor</p>}
    </aside>
  </div>
}

export function IntegrationsView({ onExpired }: { onExpired: () => void }) {
  const [active, setActive] = useState<IntegrationStatus | null>(null)
  const [allowExternal, setAllowExternal] = useState(false)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    void Promise.all([api.integration(controller.signal), api.me(controller.signal)])
      .then(([result, user]) => {
        if (!controller.signal.aborted) {
          setActive(result)
          setAllowExternal(user.allow_external_ai)
        }
      })
      .catch(failure => {
        if (controller.signal.aborted) return
        if (failure instanceof ApiError && failure.status === 401) onExpired()
        else setError(errorMessage(failure))
      })
    return () => controller.abort()
  }, [retry, onExpired])

  return <section className="list-page">
    <h1>Integrações</h1>
    <p className="page-intro">Escolha qual API de IA responde no chat e nos seus bots.</p>
    {error ? <div className="feedback" role="alert">{error}<button className="text-button" onClick={() => {
      setError('')
      setRetry(value => value + 1)
    }}>Tentar novamente</button></div> : active ? <IntegrationForm initial={active} onExpired={onExpired} allowExternal={allowExternal} />
      : <p className="loading" role="status">Carregando integração…</p>}
  </section>
}
