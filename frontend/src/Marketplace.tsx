import { Bot as BotIcon, Download, FileUp, Plug, Plus, Search, Sparkles, X } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { api, ApiError, errorMessage } from './api'
import type { Bot, BotInput, GooglePluginStatus, McpServer, SkillInfo, TemplateCatalog, TemplateListing, TemplatePackage } from './api'
import { Creature } from './Egg'
import { focuses, modelTiers, tones } from './catalog'
import { starterBots } from './starterBots'
import { SkillPicker } from './Bots'

type Tool = TemplateCatalog['tools'][number]
type Shelf = 'agentes' | 'skills' | 'apps'

const SKILL_LABELS: Record<string, string> = {
  'verificacao-e-parada': 'Verificação e parada segura',
  'navegador-eficiente': 'Navegador eficiente',
  'triagem-caixa-de-entrada': 'Triagem de caixa de entrada',
  'briefing-diario': 'Briefing diário',
  'pesquisa-confiavel': 'Pesquisa confiável',
  'escrita-google-segura': 'Escrita no Google segura',
}

const upcomingApps = [
  { name: 'HubSpot', type: 'CRM', detail: 'Contatos, negócios e tarefas' },
  { name: 'Salesforce', type: 'CRM', detail: 'Oportunidades e clientes' },
  { name: 'Pipedrive', type: 'CRM', detail: 'Funil de vendas' },
  { name: 'Notion', type: 'Workspace', detail: 'Páginas e bases de dados' },
]
type TemplateSelection = { template: TemplatePackage; listing?: TemplateListing }
const maxTemplateBytes = 24 * 1024

function download(template: TemplatePackage) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(template, null, 2)], { type: 'application/json' }))
  const link = document.createElement('a')
  link.href = url
  link.download = 'zaibot-template.json'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1_000)
}

function TemplateDialog({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  useEffect(() => {
    const dialog = ref.current
    dialog?.showModal()
    return () => dialog?.close()
  }, [])
  return <dialog ref={ref} className="template-dialog" aria-labelledby={titleId}
    onCancel={event => { event.preventDefault(); close() }}>
    <header><h2 id={titleId}>{title}</h2>
      <button className="icon-button" aria-label="Fechar" onClick={close}><X size={19} /></button>
    </header>
    {children}
  </dialog>
}

function ToolLabels({ bot, tools }: { bot: BotInput; tools: Tool[] }) {
  const chosen = tools.filter(tool => bot.default_plugins?.includes(tool.id))
  return chosen.length > 0 && <ul className="template-tools" aria-label="Ferramentas">
    {chosen.map(tool => <li key={tool.id}>{tool.name}</li>)}
  </ul>
}

function TemplateEditor({ bot, tools, published, onError }: {
  bot: Bot; tools: Tool[]; published: () => void; onError: (failure: unknown) => string;
}) {
  const [name, setName] = useState(bot.name)
  const [instructions, setInstructions] = useState(bot.instructions)
  const [description, setDescription] = useState('')
  const [selected, setSelected] = useState(bot.default_plugins ?? [])
  const [skills, setSkills] = useState(bot.skills ?? [])
  const [reviewed, setReviewed] = useState(false)
  const [busy, setBusy] = useState<'publish' | 'export' | null>(null)
  const [error, setError] = useState('')

  async function run(operation: 'publish' | 'export') {
    if (busy || !reviewed || !name.trim() || !instructions.trim()) return
    setBusy(operation)
    setError('')
    // Read only the fields that belong in the portable format.
    const template: TemplatePackage = {
      version: 1, description: description.trim(),
      bot: {
        name: name.trim(), instructions: instructions.trim(), focus: bot.focus, tone: bot.tone,
        color: bot.color, shape: bot.shape, model_tier: bot.model_tier, default_plugins: selected,
        skills,
      },
    }
    try {
      if (operation === 'publish') {
        await api.publishTemplate(bot.id, template)
        published()
      } else {
        download(await api.previewTemplate(template))
      }
    } catch (failure) {
      setError(onError(failure))
    } finally {
      setBusy(null)
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run('publish')
  }

  const canShare = !busy && reviewed && !!name.trim() && !!instructions.trim()
  return <form className="login-form template-form" onSubmit={submit}>
    <label>Nome público<input maxLength={48} required value={name} disabled={!!busy}
      onChange={event => { setName(event.target.value); setReviewed(false) }} /></label>
    <label>Descrição curta<input maxLength={280} value={description} disabled={!!busy} placeholder="O que este bot ajuda a fazer?"
      onChange={event => { setDescription(event.target.value); setReviewed(false) }} /></label>
    <label>Instruções que serão compartilhadas<textarea maxLength={1500} rows={5} required value={instructions} disabled={!!busy}
      onChange={event => { setInstructions(event.target.value); setReviewed(false) }} /></label>
    <fieldset className="template-tool-picker"><legend>Ferramentas sugeridas · até 3</legend>
      {tools.map(tool => <label key={tool.id}>
        <input type="checkbox" checked={selected.includes(tool.id)} disabled={!!busy || (selected.length >= 3 && !selected.includes(tool.id))}
          onChange={event => setSelected(current => event.target.checked ? [...current, tool.id] : current.filter(id => id !== tool.id))} />
        {tool.name}
      </label>)}
    </fieldset>
    <SkillPicker value={skills} onChange={next => { setSkills(next); setReviewed(false) }} />
    <p className="template-help">Ao publicar, qualquer pessoa com conta neste servidor pode ver e copiar o template.</p>
    <label className="template-review-check">
      <input type="checkbox" checked={reviewed} disabled={!!busy} onChange={event => setReviewed(event.target.checked)} />
      Revisei o texto e removi dados pessoais e credenciais.
    </label>
    {error && <p role="alert" className="feedback">{error}</p>}
    <div className="template-actions">
      <button type="button" className="secondary" disabled={!canShare} onClick={() => void run('export')}>
        <Download size={16} /> {busy === 'export' ? 'Exportando…' : 'Baixar JSON'}
      </button>
      <button className="primary" disabled={!canShare}>{busy === 'publish' ? 'Publicando…' : 'Publicar template'}</button>
    </div>
  </form>
}

function TemplateReview({ selection, tools, installed, withdrawn, onError }: {
  selection: TemplateSelection; tools: Tool[]; installed: (bot: Bot) => void; withdrawn: () => void;
  onError: (failure: unknown) => string;
}) {
  const { template, listing } = selection
  const { bot } = template
  const [name, setName] = useState(bot.name)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function install(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!name.trim() || busy) return
    setBusy(true)
    setError('')
    try {
      const created = listing
        ? await api.installTemplate(listing.id, name.trim())
        : await api.importTemplate(name.trim(), template)
      installed(created)
    } catch (failure) {
      setError(onError(failure))
    } finally {
      setBusy(false)
    }
  }

  async function withdraw() {
    if (!listing?.mine || busy) return
    setBusy(true)
    setError('')
    try {
      await api.unpublishTemplate(listing.id)
      withdrawn()
    } catch (failure) {
      setError(onError(failure))
    } finally {
      setBusy(false)
    }
  }

  return <>
    <div className="template-review-summary">
      <Creature size={52} shape={bot.shape} color={bot.color} />
      <div>{template.description && <p>{template.description}</p>}
        <p className="template-help">{focuses[bot.focus].label} · {tones[bot.tone].label} · {modelTiers[bot.model_tier ?? 'equilibrado'].label}</p>
      </div>
    </div>
    <ToolLabels bot={bot} tools={tools} />
    {!!bot.skills?.length && <ul className="template-tools" aria-label="Skills incluídas">
      {bot.skills.map(skill => <li key={skill}><span className="status-pill soon">{skill}</span></li>)}
    </ul>}
    <h3>Instruções do template</h3>
    <p className="template-instructions">{bot.instructions}</p>
    {!!bot.default_plugins?.length && <p className="template-help">Conecte suas contas no navegador do bot quando precisar usar essas ferramentas.</p>}
    <form className="login-form template-form" onSubmit={install}>
      <label>Nome do seu bot<input value={name} maxLength={48} required disabled={busy}
        onChange={event => setName(event.target.value)} /></label>
      {error && <p className="feedback" role="alert">{error}</p>}
      <div className="template-actions">
        {listing?.mine && <button type="button" className="text-button template-withdraw" disabled={busy}
          onClick={() => void withdraw()}>Retirar do catálogo</button>}
        {listing && <button type="button" className="secondary" disabled={busy} onClick={() => download(template)}>
          <Download size={16} /> Baixar JSON
        </button>}
        <button className="primary" disabled={busy || !name.trim()}>{busy ? 'Aguarde…' : 'Criar minha cópia'}</button>
      </div>
    </form>
  </>
}

export function Marketplace({ bots, openBot, onExpired }: {
  bots: Bot[]; openBot: (bot: Bot) => void; onExpired: () => void;
}) {
  const [catalog, setCatalog] = useState<TemplateCatalog>()
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const [query, setQuery] = useState('')
  const [mine, setMine] = useState(false)
  const [page, setPage] = useState(1)
  const [revision, setRevision] = useState(0)
  const [editing, setEditing] = useState(false)
  const [sourceId, setSourceId] = useState('')
  const [selection, setSelection] = useState<TemplateSelection | null>(null)
  const [reading, setReading] = useState(false)
  const [shelf, setShelf] = useState<Shelf>('agentes')
  const [skillCatalog, setSkillCatalog] = useState<SkillInfo[] | null>(null)
  const [google, setGoogle] = useState<GooglePluginStatus | null>(null)
  const [mcpList, setMcpList] = useState<McpServer[]>([])
  const [building, setBuilding] = useState<string | null>(null)
  const picker = useRef<HTMLInputElement>(null)
  const tools = catalog?.tools ?? []

  function report(failure: unknown) {
    if (failure instanceof ApiError && failure.status === 401) onExpired()
    return errorMessage(failure)
  }

  useEffect(() => {
    if (shelf === 'agentes') return
    const controller = new AbortController()
    if (shelf === 'skills' && !skillCatalog) {
      api.skills(controller.signal).then(view => {
        if (!controller.signal.aborted) setSkillCatalog(view.skills)
      }).catch(() => undefined)
    }
    if (shelf === 'apps') {
      api.googlePlugin(controller.signal).then(status => {
        if (!controller.signal.aborted) setGoogle(status)
      }).catch(() => undefined)
      api.mcpServers(controller.signal).then(list => {
        if (!controller.signal.aborted) setMcpList(list)
      }).catch(() => undefined)
    }
    return () => controller.abort()
  }, [shelf, skillCatalog])

  async function buildWithSkill(skill: SkillInfo) {
    setBuilding(skill.id)
    setError('')
    try {
      await api.send(
        'Quero um bot novo com a skill ' + skill.id + ' (' + skill.description + '). '
        + 'Me sugere o bot já com essa skill marcada.',
        'principal',
      )
      window.location.assign('/?bot=principal')
    } catch (failure) {
      setError(report(failure))
      setBuilding(null)
    }
  }

  useEffect(() => {
    const controller = new AbortController()
    api.templateCatalog(query, mine, page, controller.signal)
      .then(result => {
        if (!controller.signal.aborted) { setCatalog(result); setError('') }
      })
      .catch(failure => {
        if (controller.signal.aborted) return
        if (failure instanceof ApiError && failure.status === 401) onExpired()
        else setError(errorMessage(failure))
      })
    return () => controller.abort()
  }, [query, mine, page, revision, onExpired])

  async function readFile(file?: File) {
    if (!file) return
    setReading(true)
    setError('')
    try {
      if (file.size > maxTemplateBytes) throw new Error('Use um arquivo JSON de até 24 KB.')
      const data: unknown = JSON.parse(await file.text())
      if (typeof data !== 'object' || data === null || Array.isArray(data)) throw new SyntaxError()
      setSelection({ template: await api.previewTemplate(data) })
    } catch (failure) {
      setError(failure instanceof SyntaxError ? 'O arquivo não contém um template JSON válido.'
        : failure instanceof ApiError ? report(failure) : 'Não foi possível ler o arquivo. Use um JSON de até 24 KB.')
    } finally {
      setReading(false)
    }
  }

  const source = bots.find(bot => bot.id === sourceId) ?? bots[0]
  return <section className="list-page marketplace">
    <div className="marketplace-heading">
      <div><h1>Marketplace</h1><p className="page-intro">Agentes prontos para copiar, skills para montar o seu sob medida e apps para conectar.</p></div>
      {shelf === 'agentes' && <div className="template-actions">
        <input type="file" hidden ref={picker} accept=".json,application/json" onChange={event => {
          void readFile(event.target.files?.[0])
          event.target.value = ''
        }} />
        <button className="secondary" onClick={() => picker.current?.click()} disabled={reading || !catalog}>
          <FileUp size={16} /> {reading ? 'Lendo…' : 'Importar JSON'}
        </button>
        <button className="primary" onClick={() => setEditing(true)} disabled={!bots.length || !catalog}>
          <Plus size={16} /> Criar template
        </button>
      </div>}
    </div>
    <div className="marketplace-tabs marketplace-shelves" role="tablist" aria-label="Prateleiras do marketplace">
      <button type="button" className="secondary" aria-pressed={shelf === 'agentes'} onClick={() => setShelf('agentes')}><BotIcon size={15} /> Agentes</button>
      <button type="button" className="secondary" aria-pressed={shelf === 'skills'} onClick={() => setShelf('skills')}><Sparkles size={15} /> Skills</button>
      <button type="button" className="secondary" aria-pressed={shelf === 'apps'} onClick={() => setShelf('apps')}><Plug size={15} /> Apps & integrações</button>
    </div>
    {shelf === 'agentes' && <>
    <div className="marketplace-filters">
      <div className="marketplace-tabs" aria-label="Exibir templates">
        <button className="secondary" aria-pressed={!mine} onClick={() => { setMine(false); setPage(1) }}>Explorar</button>
        <button className="secondary" aria-pressed={mine} onClick={() => { setMine(true); setPage(1) }}>Meus templates</button>
      </div>
      <form className="marketplace-search" onSubmit={event => { event.preventDefault(); setQuery(search.trim()); setPage(1) }}>
        <input aria-label="Buscar templates" placeholder="Buscar templates" value={search} maxLength={80} onChange={event => setSearch(event.target.value)} />
        <button type="submit" className="icon-button" aria-label="Buscar"><Search size={18} /></button>
      </form>
    </div>
    {error && <p className="feedback" role="alert">{error}</p>}
    {!mine && <section className="starter-section" aria-label="Zaibots para começar">
      <h2>Um bom ponto de partida</h2>
      <p className="page-intro">Perfis prontos para copiar e adaptar. Nenhum deles recebe acesso a contas ou autonomia automaticamente.</p>
      <ul className="template-grid">
        {starterBots.filter(item => !query || `${item.bot.name} ${item.description}`.toLocaleLowerCase('pt-BR').includes(query.toLocaleLowerCase('pt-BR')))
          .map(item => <li className="template-card" key={item.bot.name}>
            <div className="template-card-heading">
              <Creature size={52} shape={item.bot.shape} color={item.bot.color} />
              <div><h3>{item.bot.name}</h3><p className="template-help">{focuses[item.bot.focus].label}</p></div>
            </div>
            <p className="template-card-description">{item.description}</p>
            <button type="button" className="secondary" onClick={() => setSelection({ template: item })}>Ver e criar minha cópia</button>
          </li>)}
      </ul>
    </section>}
    {!catalog && !error && <p role="status" className="loading">Carregando templates…</p>}
    {catalog?.items.length === 0 && <p className="template-empty">
      {query ? 'Nenhum template corresponde à busca.' : mine ? 'Você ainda não publicou nenhum template.' : 'Ainda não há templates publicados.'}
    </p>}
    <ul className="template-grid">
      {catalog?.items.map(item => <li className="template-card" key={item.id}>
        <div className="template-card-heading">
          <Creature size={52} shape={item.template.bot.shape} color={item.template.bot.color} />
          <div><h2>{item.template.bot.name}</h2><p className="template-help">{focuses[item.template.bot.focus].label}</p></div>
        </div>
        {item.template.description && <p className="template-card-description">{item.template.description}</p>}
        <ToolLabels bot={item.template.bot} tools={tools} />
        <button type="button" className="secondary" aria-label={`Ver template de ${item.template.bot.name}`} onClick={() => setSelection({ template: item.template, listing: item })}>
          Ver template
        </button>
      </li>)}
    </ul>
    {(page > 1 || catalog?.has_more) && <div className="template-actions marketplace-pagination">
      <button className="secondary" disabled={page === 1} onClick={() => setPage(current => current - 1)}>Anterior</button>
      <button className="secondary" disabled={!catalog?.has_more || page >= 1000} onClick={() => setPage(current => current + 1)}>Próxima</button>
    </div>}
    </>}
    {shelf === 'skills' && <section aria-label="Skills embutidas">
      <p className="page-intro">Capacidades prontas que entram no briefing do bot. A universal já vem em todos;
        as demais você escolhe por bot nas configurações dele — ou monta o agente direto daqui.</p>
      {!skillCatalog ? <p role="status" className="loading">Carregando skills…</p>
        : <ul className="template-grid">
          {skillCatalog.map(skill => <li className="template-card" key={skill.id}>
            <div className="template-card-heading">
              <span className="plugin-icon"><Sparkles size={20} /></span>
              <div><h3>{SKILL_LABELS[skill.id] ?? skill.id}</h3>
                <p className="template-help">{skill.universal ? 'sempre ligada' : skill.id}</p></div>
            </div>
            <p className="template-card-description">{skill.description}</p>
            {skill.universal
              ? <small className="template-help">Já embutida em todos os agentes, antigos e novos.</small>
              : <button type="button" className="secondary" disabled={building === skill.id}
                  onClick={() => void buildWithSkill(skill)}>
                  <Sparkles size={15} /> {building === skill.id ? 'Pedindo à ZaiZai…' : 'Montar agente com esta skill'}
                </button>}
          </li>)}
        </ul>}
    </section>}
    {shelf === 'apps' && <section aria-label="Apps e integrações">
      <p className="page-intro">O que os bots podem acessar: contas pessoais, ferramentas dos seus servidores e sistemas externos.</p>
      <ul className="template-grid">
        <li className="template-card">
          <div className="template-card-heading">
            <span className="plugin-icon"><Plug size={20} /></span>
            <div><h3>Google</h3><p className="template-help">Agenda, Gmail e Drive · alterações com aprovação</p></div>
            {google?.connected && <span className="status-pill ok">conectado</span>}
          </div>
          <p className="template-card-description">{google?.connected
            ? 'Conta ' + (google.email ?? '') + ' conectada. Escolha quais bots podem ler nas configurações de cada um.'
            : 'Conecte sua conta para os bots consultarem agenda, e-mails e Drive.'}</p>
          <button type="button" className="secondary" onClick={() => { window.location.assign('/?page=integrations') }}>
            Ir para Integrações
          </button>
        </li>
        <li className="template-card">
          <div className="template-card-heading">
            <span className="plugin-icon"><Plug size={20} /></span>
            <div><h3>Servidores MCP</h3><p className="template-help">Ferramentas dos seus sistemas, via MCP</p></div>
            <span className="status-pill soon">{mcpList.length} {mcpList.length === 1 ? 'servidor' : 'servidores'}</span>
          </div>
          <p className="template-card-description">{mcpList.length
            ? mcpList.map(server => server.name).join(', ') + '. O agente também instala novos para você, com sua aprovação.'
            : 'Nenhum servidor ainda. Adicione em Integrações — ou peça à ZaiZai para instalar um.'}</p>
          <button type="button" className="secondary" onClick={() => { window.location.assign('/?page=integrations') }}>
            Gerenciar MCPs
          </button>
        </li>
        <li className="template-card">
          <div className="template-card-heading">
            <span className="plugin-icon"><BotIcon size={20} /></span>
            <div><h3>IA própria</h3><p className="template-help">Sua chave de provedor nos bots</p></div>
          </div>
          <p className="template-card-description">Use OpenAI, Claude, Gemini, Grok ou modelo local no lugar da IA do servidor.</p>
          <button type="button" className="secondary" onClick={() => { window.location.assign('/?page=integrations') }}>
            Configurar em Integrações
          </button>
        </li>
        {upcomingApps.map(app => <li className="template-card upcoming" key={app.name}>
          <div className="template-card-heading">
            <span className="plugin-icon"><Plug size={20} /></span>
            <div><h3>{app.name}</h3><p className="template-help">{app.type} · {app.detail}</p></div>
            <span className="status-pill soon">em breve</span>
          </div>
        </li>)}
      </ul>
    </section>}
    {editing && source && <TemplateDialog title="Criar template" close={() => setEditing(false)}>
      <label className="template-source">Bot de origem
        <select value={source.id} onChange={event => setSourceId(event.target.value)}>
          {bots.map(bot => <option key={bot.id} value={bot.id}>{bot.name}</option>)}
        </select>
      </label>
      <TemplateEditor key={source.id} bot={source} tools={tools} onError={report} published={() => {
        setEditing(false); setMine(true); setSearch(''); setQuery(''); setPage(1); setRevision(value => value + 1)
      }} />
    </TemplateDialog>}
    {selection && <TemplateDialog title={selection.template.bot.name} close={() => setSelection(null)}>
      <TemplateReview selection={selection} tools={tools} installed={openBot} onError={report} withdrawn={() => {
        setSelection(null); setRevision(value => value + 1)
      }} />
    </TemplateDialog>}
  </section>
}
