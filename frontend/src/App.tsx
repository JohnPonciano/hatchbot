import { Component, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { FormEvent, KeyboardEvent, MouseEvent, ReactNode } from 'react'
import {
  ArrowLeft, ArrowRight, ArrowUp, Bell, Brain, Building2, CalendarClock, Check, CircleHelp, Clock3, Crown,
  Database, Ellipsis, FolderOpen, Gauge, Globe, History, Leaf, ListChecks, LogOut, ChevronUp, ChevronDown, Cpu, Menu, Megaphone, Mic, Phone, Pause, Pin, PinOff, Play, Plug, Plus, Radar, Repeat, Search,
  ShieldCheck, Sparkles, Square, Store, Timer, Trash2, UserRound, X,
} from 'lucide-react'
import { api, ApiError, errorMessage } from './api'
import { Markdown } from './Markdown'
import { ReplyText } from './ToolData'
import { FilePreview } from './FilePreview'
import { conversationFiles } from './FileView'
import { ClearContextDialog, ContextMeter } from './ChatContext'
import type { ChatContextUsage, ChatState } from './api'
import type { AlertPayload, Attachment, VoiceConfig, Bot, BotColor, BotInput, BotShape, BrowsePayload, CreditStatus, DevPayload, InstallMcpPayload, MemoryProposalPayload, ModelTier, Followup, McpCallPayload, Message, MyCompany, Notice, Routine, RoutineAction, RoutineGoalInput, RoutinePayload, ShowCardPayload, Task, User, WatchProposal } from './api'
import { AlertCard, WatchesView, WatchProposalCard } from './Watches'
import { RoutineCard, RoutineDialog, RoutineForm, scheduleLabel } from './Routines'
import { AccessCard, BrowsePermissionCard } from './Access'
import { InstallMcpCard, McpCallCard } from './Mcp'
import { LibraryView } from './Library'
import { DevCard } from './Dev'
import { modeText } from './Credits'
import { PlatformView } from './Platform'
import { DesktopPairView } from './DesktopPair'
import { SystemBanners } from './SystemBanners'
import { ApprovalCard, ShowCardView, intervals, ResultCard, StatusLine } from './Cards'
import { BotSettings } from './Bots'
import { BotActionsMenu, DeleteBotDialog } from './BotActions'
import { ChatMessageArticle, EditMessageDialog, MessageMenu, copyMessageText } from './MessageActions'
import type { MessageAnchor } from './MessageActions'
import type { BotMenuAnchor } from './BotActions'
import { BrowserPanel, useBrowserStatus } from './BrowserPanel'
import { BrowseCard, BuiltinOutput, ComposerExtras, FILE_ACCEPT, IMAGE_ACCEPT, isBuiltin, isUserExtras, MessageExtras, PlusMenu, useUploads } from './ChatExtras'
import { BotAvatar, Creature } from './Egg'
import { useVoiceConfig, VoiceCall, VoiceInput } from './Voice'
import type { Mood } from './Egg'
import { DelegationCard, DelegationDialog } from './Delegation'
import { Hatch } from './Hatch'
import { IntegrationsView } from './Integrations'
import { BotSuggestion } from './BotSuggestion'
import { InvitationView, WorkspaceAdmin } from './WorkspaceAdmin'
import { PasswordGate, ProfileView } from './Profile'
import { checkTargetLabel, focuses, modelTiers, tierOptions } from './catalog'
import { AuthModes, ConfirmRegistration, InviteOnlyRegistration, RequestAccess, RequestRegistration, RequestPasswordRecovery, ResetPassword } from './CompanyRegistration'
import { UsageView } from './Usage'
import { Marketplace } from './Marketplace'
import type { SignupMode } from './CompanyRegistration'
import { browserSubscription, PushSettings } from './PushSettings'

const dateFormat = new Intl.DateTimeFormat('pt-BR', {
  dateStyle: 'short', timeStyle: 'medium',
})
const timeFormat = new Intl.DateTimeFormat('pt-BR', { hour: '2-digit', minute: '2-digit' })
const dayFormat = new Intl.DateTimeFormat('pt-BR', { weekday: 'long', hour: '2-digit', minute: '2-digit' })
const formatDate = (value: string) => dateFormat.format(new Date(value))
const demoEmails = ['ana@demo.local', 'bruno@demo.local']
const pages = { profile: 'Perfil', marketplace: 'Marketplace', biblioteca: 'Biblioteca', tasks: 'Tarefas', notifications: 'Notificações', watches: 'Vigias', integrations: 'Integrações', usage: 'Uso e limites', workspace: 'Workspace', platform: 'Plataforma' }
type Page = keyof typeof pages
const mobileLayout = '(max-width: 760px)'
const botIdPattern = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i

function pushDestination(search: string) {
  const params = new URLSearchParams(search)
  const bot = params.get('bot')
  return {
    notices: params.get('page') === 'notifications',
    bot: bot && (bot === 'principal' || botIdPattern.test(bot)) ? bot : null,
  }
}
const HANNI: Bot = {
  id: 'principal', name: 'ZaiZai', focus: 'custom', tone: 'friendly', color: 'pearl', shape: 'flower', pinned: true,
  external_autonomy: false,
  computer_enabled: true,
  instructions: 'Oi! Eu sou a ZaiZai. Te ajudo a usar o app, dou dicas e sugiro bots para cada trabalho da sua rotina.',
}
const greeting = () => {
  const hour = new Date().getHours()
  return hour < 12 ? 'Bom dia' : hour < 18 ? 'Boa tarde' : 'Boa noite'
}

type MagicAction = { icon: typeof Sparkles; title: string; content: string; agent?: boolean; web?: boolean }

/** Ações de um toque ("automágicas"): um clique envia, com modo agente/busca quando o trabalho pede. */
function quickActions(bot: Bot, isPrimary: boolean): MagicAction[] {
  if (isPrimary) return [
    { icon: Sparkles, title: 'Briefing do meu dia', content: 'Me traz um briefing do meu dia: o que está pendente comigo, quem está esperando minha resposta e o que merece atenção primeiro. Use só o que você consegue verificar e me diga o que não deu para verificar.' },
    { icon: Radar, title: 'Quem chamou?', content: 'Quem chamou nas minhas conversas recentes e o que está esperando resposta minha? Se precisar, use o Triagem de Mensagens para verificar.' },
    { icon: Plus, title: 'Criar um bot sob medida', content: 'Quero um bot novo para um trabalho meu. Me faça até duas perguntas rápidas — o que ele faz, onde (site, WhatsApp, e-mail, planilha) e com que frequência — e depois sugira o bot pronto.' },
  ]
  const hay = `${bot.name} ${bot.instructions}`.toLowerCase()
  if (/whats|mensag|triagem|inbox|e-mail|email/.test(hay)) return [
    { icon: Radar, title: 'Resumo da semana no WhatsApp', agent: true, content: 'Verifique meu WhatsApp já conectado: leia as conversas recentes da última semana (sem enviar nada por enquanto) e me traga um resumo — quem chamou, assuntos principais e pendências.' },
    { icon: ListChecks, title: 'Quem espera resposta?', agent: true, content: 'No meu WhatsApp já conectado, quem está esperando uma resposta minha agora? Mostre só quem realmente está esperando, sem enviar nada.' },
  ]
  if (/agenda|financ|calend/.test(hay)) return [
    { icon: CalendarClock, title: 'Agenda de hoje', content: 'Como está minha agenda de hoje? Use apenas as fontes conectadas e me diga o que não consegui verificar.' },
    { icon: ListChecks, title: 'Pendências da semana', content: 'Quais são minhas pendências desta semana? Liste por urgência, só com o que você consegue verificar nas fontes conectadas.' },
  ]
  if (/notícia|noticia|pesquis|news/.test(hay)) return [
    { icon: Globe, title: 'Notícias de hoje', web: true, content: 'Busque na web as principais notícias de hoje sobre tecnologia e IA no Brasil e resuma em até 5 tópicos, com link e data de cada fonte.' },
    { icon: Search, title: 'Resumo da semana em notícias', web: true, content: 'Busque na web um resumo das principais notícias da semana sobre tecnologia e IA no Brasil, com link e data de cada fonte.' },
  ]
  return prompts.map(prompt => ({ ...prompt }))
}

/** Destaca @Nome dos bots da equipe no texto. */
const LINK = /https?:\/\/[^\s<>"'`]+/g

/** Texto da mensagem com links clicáveis (só http e https) e as menções @Nome destacadas. */
function withMentions(text: string, names: string[]): ReactNode {
  if (!text.includes('http')) return mentionsOnly(text, names)
  const parts: ReactNode[] = []
  let last = 0
  for (const match of text.matchAll(LINK)) {
    // Pontuação no fim ("…matéria.") não faz parte do link.
    const url = match[0].replace(/[.,;:!?)\]]+$/, '')
    parts.push(mentionsOnly(text.slice(last, match.index), names))
    parts.push(<a key={`link-${match.index}`} className="message-link" href={url} target="_blank" rel="noreferrer noopener">{url}</a>)
    last = match.index + url.length
  }
  parts.push(mentionsOnly(text.slice(last), names))
  return parts
}

function mentionsOnly(text: string, names: string[]): ReactNode {
  if (!names.length || !text.includes('@')) return text
  const escaped = [...names].sort((a, b) => b.length - a.length).map(name => name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  const pattern = new RegExp(`(?<![\\p{L}\\p{N}_@])@(${escaped.join('|')})(?![\\p{L}\\p{N}_])`, 'giu')
  const parts: ReactNode[] = []
  let last = 0
  for (const match of text.matchAll(pattern)) {
    parts.push(text.slice(last, match.index), <span key={match.index} className="mention">{match[0]}</span>)
    last = match.index + match[0].length
  }
  parts.push(text.slice(last))
  return parts
}

function DotMark({ className = '' }: { className?: string }) {
  return <span className={`dot-mark ${className}`} aria-hidden="true"><Creature shape="flower" color="pearl" size={30} /></span>
}

function Brand() {
  return <div className="brand"><DotMark /><div><strong>ZaiZai</strong><small>Uma equipe só pra você</small></div></div>
}

function Feedback({ children }: { children: ReactNode }) {
  return <div className="feedback" role="alert">{children}</div>
}

/** Cartão de memória proposta pelo agente: só entra na memória dos bots depois do OK da pessoa. */
function MemoryProposalCard({ payload, report, onChanged }: {
  payload: MemoryProposalPayload; report: (error: unknown) => void; onChanged: () => void;
}) {
  const [busy, setBusy] = useState<'approve' | 'reject' | null>(null)

  async function decide(approve: boolean) {
    setBusy(approve ? 'approve' : 'reject')
    try {
      await api.reviewMemory(payload.memory_id, approve)
      onChanged()
    } catch (error) {
      report(error)
    } finally {
      setBusy(null)
    }
  }

  const labels: Record<MemoryProposalPayload['status'], string> = {
    pending: 'Esperando sua confirmação', confirmed: 'Guardado na memória', rejected: 'Não guardado',
  }
  return <div className={`card memory-card ${payload.status}`}>
    <div className="card-heading">
      <Brain size={16} />
      <strong>Guardar na memória</strong>
      <span className="status-pill soon">memória</span>
    </div>
    <p className="card-summary">{payload.fact}</p>
    {payload.status === 'pending' ? <>
      <p className="mcp-warning">O agente quer lembrar disto nas próximas conversas. Só entra na memória depois do seu OK.</p>
      <div className="card-actions">
        <button className="primary small" disabled={!!busy} onClick={() => void decide(true)}><Check size={15} /> {busy === 'approve' ? 'Guardando…' : 'Guardar'}</button>
        <button className="secondary small" disabled={!!busy} onClick={() => void decide(false)}><X size={15} /> {busy === 'reject' ? 'Recusando…' : 'Não guardar'}</button>
      </div>
    </> : <small role="status" className={`memory-status ${payload.status}`}>{labels[payload.status]}</small>}
  </div>
}

const LOGIN_CREATURES: {
  shape: BotShape; color: BotColor; size: number; top: string; left: string; delay: string; opacity: number
}[] = [
  { shape: 'flower', color: 'violet', size: 120, top: '14%', left: '10%', delay: '0s', opacity: .8 },
  { shape: 'round', color: 'teal', size: 72, top: '22%', left: '84%', delay: '.8s', opacity: .7 },
  { shape: 'star', color: 'gold', size: 92, top: '68%', left: '6%', delay: '1.6s', opacity: .65 },
  { shape: 'bean', color: 'pink', size: 104, top: '76%', left: '88%', delay: '.4s', opacity: .75 },
  { shape: 'square', color: 'sky', size: 64, top: '8%', left: '62%', delay: '2.1s', opacity: .55 },
  { shape: 'clover', color: 'moss', size: 80, top: '86%', left: '34%', delay: '1.2s', opacity: .6 },
  { shape: 'round', color: 'ember', size: 56, top: '40%', left: '94%', delay: '2.6s', opacity: .5 },
  { shape: 'flower', color: 'pearl', size: 88, top: '48%', left: '3%', delay: '1s', opacity: .45 },
]

function LoginView({ onLogin, onSignup, onForgot }: {
  onLogin: (user: User) => void; onSignup: (mode: SignupMode) => void; onForgot: () => void;
}) {
  const [email, setEmail] = useState('')
  const [demo, setDemo] = useState(false)
  const [registration, setRegistration] = useState<SignupMode>()
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [choices, setChoices] = useState<{ company_id: string; name: string; role: string | null }[] | null>(null)
  const passwordInput = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const controller = new AbortController()
    void api.publicConfig(controller.signal).then(config => {
      if (!controller.signal.aborted) {
        setDemo(config.demo)
        setRegistration(config.local_registration ? 'local' : config.signup_requests ? 'access' : config.registration ? 'email' : 'invite')
      }
    }).catch(failure => {
      if (!controller.signal.aborted) { setRegistration('invite'); setError(errorMessage(failure)) }
    })
    return () => controller.abort()
  }, [])

  function finish(user: User) {
    localStorage.setItem(PICKED_COMPANY, user.company_id ?? '')
    onLogin(user)
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      finish(await api.login(email, password))
    } catch (error) {
      if (error instanceof ApiError && error.status === 409 && error.data?.companies?.length) {
        setChoices(error.data.companies)
      } else {
        setError(errorMessage(error))
      }
    } finally {
      setBusy(false)
    }
  }

  async function chooseCompany(companyId: string) {
    setBusy(true)
    setError('')
    try {
      finish(await api.login(email, password, companyId))
    } catch (error) {
      setError(errorMessage(error))
    } finally {
      setBusy(false)
    }
  }

  return <main className="login-shell">
    <div className="login-creatures" aria-hidden="true">
      {LOGIN_CREATURES.map((creature, index) => (
        <span key={index} className="login-creature"
          style={{ top: creature.top, left: creature.left, animationDelay: creature.delay, opacity: creature.opacity }}>
          <Creature shape={creature.shape} color={creature.color} size={creature.size} />
        </span>
      ))}
    </div>
    <section className="login-card">
      <Brand />
      {!choices && <AuthModes mode="login" pending={!registration} change={() => onSignup(registration ?? 'invite')} />}
      {choices ? <>
        <div className="login-heading">
          <h1>Escolha a empresa</h1>
          <p>Este e-mail existe em mais de um workspace. Escolha em qual você quer entrar.</p>
        </div>
        <div className="company-choices">
          {choices.map(company => <button key={company.company_id} type="button" className="company-choice"
            disabled={busy} onClick={() => void chooseCompany(company.company_id)}>
            <strong>{company.name}</strong>
            <small>{company.role === 'admin' ? 'Administrador' : 'Membro'}</small>
          </button>)}
        </div>
        {error && <Feedback>{error}</Feedback>}
        <button type="button" className="text-button" disabled={busy} onClick={() => { setChoices(null); setError('') }}>
          Voltar
        </button>
      </> : <>
      <div className="login-heading">
        <h1>Entre no seu espaço</h1>
        <p>Entre com seu e-mail de trabalho ou abra o convite enviado pelo administrador.</p>
      </div>
      <form onSubmit={submit} className="login-form">
        <label>E-mail<input value={email} type="email" autoComplete="username" onChange={e => setEmail(e.target.value)} required /></label>
        <label>Senha<input ref={passwordInput} value={password} type="password" autoComplete="current-password" onChange={e => setPassword(e.target.value)} required /></label>
        <button type="button" className="text-button" onClick={onForgot}>Esqueci minha senha</button>
        {error && <Feedback>{error}</Feedback>}
        <button className="primary full" disabled={busy}>{busy ? 'Entrando…' : 'Entrar no ZaiZai'}<ArrowRight size={17} /></button>
      </form>
      </>}
      {demo && <div className="demo-accounts">
        <span>Contas de demonstração</span>
        <div>{demoEmails.map(account => <button className="text-button" type="button" key={account} onClick={() => {
          setEmail(account)
          passwordInput.current?.focus()
        }}>{account}</button>)}</div>
      </div>}
    </section>
    <p className="login-footer"><ShieldCheck size={16} />{demo ? 'Ambiente de demonstração' : 'Acesso privado ao workspace'}</p>
  </main>
}

/** Seletor de empresa logo após o login: suas empresas e, para super admin, todas as demais. */
/** Última empresa escolhida neste aparelho: abrir o app de novo não repete a pergunta. */
const PICKED_COMPANY = 'zz-company-picked'

function CompanyPicker({ user, companies, error, onPick, onDismiss }: {
  user: User; companies: MyCompany[]; error: string;
  onPick: (company: MyCompany) => void; onDismiss: () => void;
}) {
  return <main className="login-shell">
    <section className="login-card">
      <Brand />
      <div className="login-heading">
        <h1>Escolha a empresa</h1>
        <p>{user.platform_admin
          ? 'Você entrou como super admin. Escolha em qual empresa quer trabalhar agora.'
          : 'Este e-mail existe em mais de um workspace. Escolha em qual quer entrar.'}</p>
      </div>
      <div className="company-choices">
        {companies.map(company => {
          const current = company.company_id === user.company_id
          return <button key={company.company_id} type="button" className="company-choice"
            disabled={company.suspended && !user.platform_admin} onClick={() => onPick(company)}>
            <strong>{company.name} {current && <span className="status-pill ok">atual</span>}</strong>
            <small>{company.via_platform
              ? 'Acesso de super admin'
              : company.role === 'admin' ? 'Administrador' : 'Membro'}
              {company.suspended ? ' · suspensa' : ''}</small>
          </button>
        })}
      </div>
      {error && <Feedback>{error}</Feedback>}
      <button type="button" className="text-button" onClick={onDismiss}>Continuar aqui mesmo</button>
    </section>
    <p className="login-footer"><ShieldCheck size={16} />{user.company}</p>
  </main>
}

function Empty({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return <div className="empty-state"><span className="empty-icon">{icon}</span><h2>{title}</h2><p>{children}</p></div>
}

const prompts = [
  { icon: Megaphone, title: 'Disparos que falharam', content: 'Cruza os leads da campanha com os disparos que falharam e prepara tarefas.' },
  { icon: Database, title: 'Checar o CRM', content: 'Tem lead de formulário que não chegou no CRM?' },
  { icon: Timer, title: 'Agendar uma checagem', content: 'Me avisa em dois minutos se ainda tem lead faltando.' },
  { icon: History, title: 'Rever a última checagem', content: 'E o lead de antes?' },
]

/** Próximos passos que o bot sugeriu na última resposta: viram botões que mandam o texto. */
function suggestionsOf(message: Message | undefined): string[] {
  if (!message || message.role !== 'assistant' || !message.payload || !('suggestions' in message.payload)) return []
  const items = message.payload.suggestions
  return Array.isArray(items) ? items.filter((item): item is string => typeof item === 'string').slice(0, 3) : []
}

/** Passos registrados do turno, na resposta final do agente. */
function turnStepsOf(message: Message): [string, boolean][] {
  if (!message.payload || !('turn_steps' in message.payload)) return []
  const items = message.payload.turn_steps
  if (!Array.isArray(items)) return []
  return items
    .filter((item): item is [string, boolean] =>
      Array.isArray(item) && typeof item[0] === 'string' && typeof item[1] === 'boolean')
    .slice(0, 50)
}

/** Uma mensagem com payload inesperado vira um aviso inline — nunca a tela toda. */
class MessageBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  componentDidCatch(error: unknown) { console.error('Mensagem não pôde ser exibida', error) }
  render() {
    return this.state.failed
      ? <div className="message-error">Esta mensagem não pôde ser exibida aqui.</div>
      : this.props.children
  }
}

function TurnSteps({ steps }: { steps: [string, boolean][] }) {
  return <details className="turn-steps">
    <summary>Feito nesta resposta ({steps.length})</summary>
    <ul>
      {steps.map(([label, ok], index) => <li key={index} className={ok ? 'ok' : 'failed'}>
        {ok ? <Check size={13} /> : <X size={13} />}<span>{label}</span>
      </li>)}
    </ul>
  </details>
}

function gapSeparator(previous: Message | undefined, current: Message) {
  if (!previous) return true
  return Date.parse(current.created_at) - Date.parse(previous.created_at) > 30 * 60 * 1000
}

export type BrowseTarget = { id: string; takeOver?: boolean }

function AgentBrowserButton({ botId, onOpen }: { botId: string; onOpen: () => void }) {
  const { status } = useBrowserStatus(botId)
  const running = status?.running === true
  const label = running ? 'Navegador aberto. Ver tela' : 'Abrir navegador'
  return <button className="icon-button agent-browser" onClick={onOpen} title={label} aria-label={label}>
    <Globe size={18} aria-hidden="true" />
    {running && <span className="agent-browser-running" aria-hidden="true" />}
  </button>
}

function BotChat({ user, bot, team, report, onSent, browse, pulse, onBotCreated, openBot, railOpen, voice, step, stream }: {
  voice: VoiceConfig | null; step?: string; stream?: string;
  user: User; bot: Bot; team: Bot[]; report: (error: unknown) => void; onSent: () => void; browse: (target: BrowseTarget) => void; pulse: number;
  onBotCreated: (bot: Bot) => void; openBot: (id: string) => void; railOpen: boolean;
}) {
  const [picked, setPicked] = useState(0)
  const [caret, setCaret] = useState(0)
  const [menuClosed, setMenuClosed] = useState(false)
  const [messages, setMessages] = useState<Message[]>([])
  const [ready, setReady] = useState(false)
  const [hasMore, setHasMore] = useState(false)
  const [loadingOlder, setLoadingOlder] = useState(false)
  // UI-01: rascunho guardado por bot (sobrevive à troca de conversa e ao refresh até enviar).
  const draftKey = `zz-draft:${bot.id}`
  const [draftValue, setDraftValue] = useState(() => localStorage.getItem(draftKey) ?? '')
  const setDraft = useCallback((next: string | ((current: string) => string)) => {
    setDraftValue(current => {
      const value = typeof next === 'function' ? next(current) : next
      if (value) localStorage.setItem(draftKey, value); else localStorage.removeItem(draftKey)
      return value
    })
  }, [draftKey])
  const draft = draftValue
  const [thinking, setThinking] = useState(false)
  const [searchMode, setSearchMode] = useState<'web' | 'research'>()
  const [working, setWorking] = useState('')
  // O servidor ainda está respondendo (a resposta roda em segundo plano, mesmo com a janela fechada).
  const [serverBusy, setServerBusy] = useState(false)
  const [browserBusy, setBrowserBusy] = useState(false)
  const [context, setContext] = useState<ChatContextUsage>()
  const [clearOpen, setClearOpen] = useState(false)
  const clearedThrough = useRef(0)
  const [routineDraft, setRoutineDraft] = useState<string>()
  const [messageMenu, setMessageMenu] = useState<MessageAnchor | null>(null)
  const [editing, setEditing] = useState<Message | null>(null)
  const [copied, setCopied] = useState(false)
  const dismissMessageMenu = useCallback(() => setMessageMenu(null), [])
  const [clock, setClock] = useState(() => Date.now())
  const [plusOpen, setPlusOpen] = useState(false)
  const [delegating, setDelegating] = useState(false)
  const [plugins, setPlugins] = useState<string[]>(() => bot.default_plugins ?? [])
  const [openFile, setOpenFile] = useState<Attachment>()
  // Modo agente fica ligado por padrão em cada bot; desligar fica lembrado só para aquele bot.
  const agentKey = `zz-agent-off:${bot.id}`
  const [agentMode, setAgentModeState] = useState(() => bot.id !== HANNI.id && localStorage.getItem(agentKey) !== '1')
  const setAgentMode = (next: boolean | ((value: boolean) => boolean)) => setAgentModeState(current => {
    const value = typeof next === 'function' ? next(current) : next
    if (value) localStorage.removeItem(agentKey); else localStorage.setItem(agentKey, '1')
    return value
  })
  const [dragging, setDragging] = useState(false)
  const [credit, setCredit] = useState<CreditStatus | null>(null)
  const [creditHidden, setCreditHidden] = useState('')
  const uploads = useUploads(report)
  const imagePicker = useRef<HTMLInputElement>(null)
  const filePicker = useRef<HTMLInputElement>(null)
  const delegates = team.filter(member => member.id !== HANNI.id && member.id !== bot.id)
  const names = team.map(member => member.name)
  const byName = new Map(team.map(member => [member.name.toLowerCase(), member]))
  // "@Li" antes do cursor abre a lista de bots para citar.
  const typed = /(?:^|\s)@([\p{L}\p{N}_-]{0,24})$/u.exec(draft.slice(0, caret))
  const mentionQuery = typed ? typed[1].toLowerCase() : null
  const suggestions = mentionQuery === null || menuClosed ? []
    : team.filter(member => member.id !== bot.id && member.name.toLowerCase().startsWith(mentionQuery)).slice(0, 6)

  function pick(member: Bot) {
    const start = caret - (mentionQuery?.length ?? 0) - 1
    const next = `${draft.slice(0, start)}@${member.name} ${draft.slice(caret)}`
    const position = start + member.name.length + 2
    pendingCaret.current = position
    setDraft(next)
    setCaret(position)
    setPicked(0)
  }
  // Posiciona o cursor logo depois de "@Nome " no mesmo quadro em que o texto muda,
  // para quem digita rápido não ver as letras caírem fora de ordem.
  const pendingCaret = useRef<number | null>(null)
  useLayoutEffect(() => {
    const position = pendingCaret.current
    if (position === null || !input.current) return
    pendingCaret.current = null
    input.current.focus()
    input.current.setSelectionRange(position, position)
  }, [draft])
  const scroll = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const latest = messages.at(-1)?.id
  const isPrimary = bot.id === HANNI.id
  const botId = isPrimary ? undefined : bot.id
  const { status: browserStatus } = useBrowserStatus(bot.id, !isPrimary && (plusOpen || plugins.length > 0))
  const appName = (id: string) => browserStatus?.apps.find(app => app.id === id)?.name ?? id
  const uploading = uploads.files.some(item => item.status === 'uploading')
  const readyFiles = uploads.files.filter(item => item.status === 'ready' && item.attachment)
  const canSend = (!!draft.trim() || (!searchMode && readyFiles.length > 0)) && !uploading
  const [recording, setRecording] = useState(false)

  const apply = useCallback((recent: Message[], state: ChatState) => {
    const cutoff = state.context?.cleared_through ?? 0
    if (cutoff < clearedThrough.current) return
    const wasCleared = cutoff > clearedThrough.current
    clearedThrough.current = cutoff
    const visible = recent.filter(message => message.id > cutoff)
    setMessages(current => {
      const oldest = visible[0]?.id
      const pending = wasCleared ? [] : current.filter(message => message.id === Number.MAX_SAFE_INTEGER)
      const synced = visible.some(message => message.role === 'user' && pending.some(item => item.content === message.content))
      return [
        ...current.filter(message => oldest !== undefined && message.id > cutoff && message.id < oldest),
        ...visible,
        ...(synced ? [] : pending),
      ]
    })
    if (wasCleared) {
      setMessageMenu(null)
      setEditing(null)
      setRoutineDraft(undefined)
    }
    setReady(true)
    if (wasCleared || visible.length === 50) setHasMore(visible.length === 50)
    setServerBusy(state.busy)
    setBrowserBusy(Boolean(state.browsing))
    setContext(state.context)
  }, [])

  const refresh = useCallback(async () => {
    const [recent, state] = await Promise.all([api.chat(botId), api.chatState(botId)])
    apply(recent, state)
  }, [apply, botId])

  useEffect(() => {
    const controller = new AbortController()
    // A cada aviso ou ao voltar para a janela, atualiza o histórico e o contexto juntos.
    void Promise.all([api.chat(botId, undefined, controller.signal), api.chatState(botId, controller.signal)])
      .then(([recent, state]) => {
        if (controller.signal.aborted) return
        apply(recent, state)
        if (!document.hidden && !(railOpen && matchMedia(mobileLayout).matches)) {
          return api.markRead(botId).then(onSent)
        }
      })
      .catch((error: unknown) => { if (!controller.signal.aborted) report(error) })
    return () => controller.abort()
  }, [apply, botId, report, pulse, onSent, railOpen])

  useEffect(() => {
    if (!matchMedia(mobileLayout).matches && matchMedia('(pointer: fine)').matches) {
      input.current?.focus({ preventScroll: true })
    }
  }, [bot.id])
  useEffect(() => {
    if (scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight
  }, [latest, working, ready, railOpen, stream])
  useEffect(() => {
    const timer = window.setInterval(() => setClock(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])

  useEffect(() => {
    if (!copied) return
    const timer = window.setTimeout(() => setCopied(false), 1800)
    return () => window.clearTimeout(timer)
  }, [copied])

  const loadCredit = useCallback(() => {
    api.credits().then(setCredit).catch(() => undefined)
  }, [])
  useEffect(loadCredit, [loadCredit])
  const creditNotice = credit && credit.mode !== 'byok' && (credit.mode !== 'normal' || credit.warning)
    ? credit.mode === 'normal'
      ? 'Os créditos de IA estão perto do limite. Veja os detalhes em Uso e limites.'
      : modeText(credit)
    : ''

  async function send(content: string, withExtras = false, source?: 'voice', magic?: { agent?: boolean; web?: boolean }) {
    const attachments = withExtras ? readyFiles.flatMap(item => item.attachment ? [item.attachment] : []) : []
    if ((!content.trim() && !attachments.length) || working || serverBusy || browserBusy || (withExtras && uploading)) return
    if (withExtras && searchMode && !content.trim()) return
    if (magic?.agent) setAgentMode(true)
    const chosen = withExtras ? plugins : []
    const agent = withExtras && (agentMode || magic?.agent)
    if (!source) setDraft('')
    if (withExtras) { uploads.clear(); if (!bot.default_plugins?.length) setPlugins([]) }
    setWorking('send')
    const extras = attachments.length || chosen.length || agent || source
      ? { attachments, plugins: chosen.map(appName), agent, ...(source ? { source } : {}) } : null
    const optimistic: Message = {
      id: Number.MAX_SAFE_INTEGER, role: 'user', bot_name: null, content: content.trim(),
      created_at: new Date().toISOString(), proposal_id: null, run_at: null, task_id: null, payload: extras,
    }
    setMessages(current => [...current, optimistic])
    try {
      await api.send(content.trim(), botId, {
        attachmentIds: attachments.map(item => item.id), plugins: chosen, agent, source,
        thinking: withExtras && thinking,
        searchWeb: withExtras && (searchMode === 'web' || magic?.web),
        deepResearch: withExtras && searchMode === 'research',
      })
      if (withExtras) {
        setThinking(false)
        setSearchMode(undefined)
      }
    } catch (error) {
      report(error)
    } finally {
      try {
        await refresh()
      } catch (error) {
        report(error)
      }
      setMessages(current => current.filter(message => message.id !== Number.MAX_SAFE_INTEGER))
      setWorking('')
      onSent()
      loadCredit()
    }
  }

  async function searchFromOffer(id: number) {
    if (working || serverBusy || browserBusy) return
    setWorking('send')
    try {
      await api.useWebSearchOffer(id, botId)
      await refresh()
      onSent()
      loadCredit()
    } catch (error) {
      report(error)
    } finally {
      setWorking('')
    }
  }

  async function resend(id: number, content: string) {
    await api.send(content, botId, { editId: id })
    setServerBusy(true)
    void refresh().catch(report)
    onSent()
    loadCredit()
  }

  async function stop() {
    setWorking('stop')
    try {
      await api.stopChat(botId)
      await refresh()
      onSent()
    } catch (error) {
      report(error)
    } finally {
      setWorking('')
    }
  }

  async function copy(anchor: MessageAnchor) {
    dismissMessageMenu()
    try {
      await copyMessageText(anchor.message.content)
      setCopied(true)
      anchor.trigger?.focus({ preventScroll: true })
    } catch (error) {
      report(error)
    }
  }

  async function confirm(id: string) {
    setWorking(id)
    try {
      await api.confirm(id)
      await refresh()
      onSent()
    } catch (error) {
      report(error)
    } finally {
      setWorking('')
    }
  }

  async function clearContext() {
    const next = await api.clearChat(botId)
    apply([], { busy: false, context: next })
    setHasMore(false)
    onSent()
  }

  async function compactContext() {
    if (working) return
    setWorking('send')
    try {
      const result = await api.compactChat(botId)
      apply([], { busy: false, context: result.context })
      setHasMore(false)
      onSent()
    } catch (error) {
      report(error)
    } finally {
      setWorking('')
    }
  }

  async function loadOlder() {
    setLoadingOlder(true)
    try {
      const cutoff = clearedThrough.current
      const previous = await api.chat(botId, messages[0]?.id)
      if (cutoff !== clearedThrough.current) return
      const visible = previous.filter(message => message.id > cutoff)
      setMessages(current => [...visible, ...current])
      setHasMore(visible.length === 50)
    } catch (error) {
      report(error)
    } finally {
      setLoadingOlder(false)
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void send(draft, true)
  }

  function togglePlugin(id: string) {
    setPlugins(current => current.includes(id) ? current.filter(item => item !== id) : [...current, id].slice(-3))
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (suggestions.length && !event.nativeEvent.isComposing) {
      const current = Math.min(picked, suggestions.length - 1)
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault()
        setPicked((current + (event.key === 'ArrowDown' ? 1 : suggestions.length - 1)) % suggestions.length)
        return
      }
      if (event.key === 'Enter' || event.key === 'Tab') {
        event.preventDefault()
        pick(suggestions[current])
        return
      }
      if (event.key === 'Escape') {
        event.preventDefault()
        setMenuClosed(true)
        return
      }
    }
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      void send(draft, true)
    }
  }

  const latestReply = messages.at(-1)
  const webSearchOffer = latestReply?.payload && 'web_search_message_id' in latestReply.payload
    && latestReply.payload.web_search_message_id && !latestReply.payload.web_search_used ? latestReply.id : undefined
  const suggestedReplies = suggestionsOf(latestReply)

  return <section className="chat" aria-label={`Conversa com ${bot.name}`}>
    {openFile && <FilePreview file={openFile} files={conversationFiles(messages, openFile)} open={setOpenFile} close={() => setOpenFile(undefined)}
      ask={file => { setDraft(`Mude o arquivo ${file.name}: `); input.current?.focus() }} />}
    <div className="chat-scroll" ref={scroll}>
      <div className="chat-inner">
        {!ready ? <p className="loading">Carregando conversa…</p> : messages.length === 0
          ? <div className="welcome">
            <Creature shape={bot.shape} color={bot.color} size={88} className="bounce" mood={working ? 'working' : 'awake'} />
            <h1>{isPrimary ? `${greeting()} — sou a ZaiZai` : `Fale com ${bot.name}`}</h1>
            <p>{isPrimary ? 'Peça qualquer resultado: eu executo, delego para o bot certo ou crio um especialista sob medida. Um toque nos atalhos já começa.' : bot.instructions}</p>
            <div className="prompts">
              {quickActions(bot, isPrimary).map(({ icon: Icon, title, content, agent, web }) => <button key={title} onClick={() => void send(content, true, undefined, { agent, web })} className="prompt">
                <Icon size={17} /><span>{title}</span>
              </button>)}
            </div>
          </div>
          : <>
            {hasMore && <button className="older text-button" disabled={loadingOlder} onClick={() => void loadOlder()}><History size={16} /> Mensagens anteriores</button>}
            <div className="messages" role="log" aria-label="Histórico da conversa">
              {messages.map((message, index) => <div key={message.id} className="message-group">
                {gapSeparator(messages[index - 1], message) && <div className="day-separator">{dayFormat.format(new Date(message.created_at))}</div>}
                {message.role === 'assistant' && message.bot_name && message.bot_name !== bot.name
                  && messages[index - 1]?.bot_name !== message.bot_name && <div className="message-author">
                  {byName.get(message.bot_name.toLowerCase())
                    ? <Creature shape={byName.get(message.bot_name.toLowerCase())!.shape} color={byName.get(message.bot_name.toLowerCase())!.color} size={18} />
                    : null}
                  <span>{message.bot_name}</span>
                </div>}
                <MessageBoundary><ChatMessageArticle message={message} time={timeFormat.format(new Date(message.created_at))} onActions={setMessageMenu}>
                  {message.kind === 'browse' && message.payload && 'goal' in message.payload
                    ? <BrowseCard payload={message.payload as BrowsePayload}
                      bot={team.find(member => member.id === (message.payload as BrowsePayload).bot_id) ?? byName.get((message.payload as BrowsePayload).bot_name.toLowerCase())}
                      report={report}
                      onOpen={takeOver => {
                        const payload = message.payload as BrowsePayload
                        const id = payload.bot_id ?? byName.get(payload.bot_name.toLowerCase())?.id
                        if (id) browse({ id, takeOver })
                      }} />
                    : message.kind === 'dev' && message.payload && 'branch' in message.payload
                      ? <DevCard payload={message.payload as DevPayload} approvalId={message.approval_id}
                        report={report} onChanged={() => { void refresh(); onSent() }} />
                    : message.payload?.action === 'install_mcp' && message.payload && 'url' in message.payload
                      ? <InstallMcpCard payload={message.payload as InstallMcpPayload} approvalId={message.approval_id}
                        report={report} onChanged={() => { void refresh(); onSent() }} />
                    : message.payload?.action === 'memory_proposal' && message.payload && 'memory_id' in message.payload
                      ? <MemoryProposalCard payload={message.payload as MemoryProposalPayload}
                        report={report} onChanged={() => { void refresh(); onSent() }} />
                    : message.payload?.action === 'show_card' && message.payload && 'card' in message.payload
                      ? <ShowCardView payload={message.payload as ShowCardPayload} />
                    : (message.kind === 'mcp' || message.payload?.action === 'mcp_call' || message.payload?.action === 'google_call' || message.payload?.action === 'computer_call') && message.payload && 'tool' in message.payload
                      ? <McpCallCard payload={message.payload as McpCallPayload} approvalId={message.approval_id}
                        report={report} onChanged={() => { void refresh(); onSent() }} />
                    : message.payload?.action === 'access_request'
                      ? <AccessCard payload={message.payload} approvalId={message.approval_id}
                        report={report} onChanged={() => { void refresh(); onSent() }} />
                    : message.payload?.action === 'browse_permission'
                      ? <BrowsePermissionCard payload={message.payload} approvalId={message.approval_id}
                        report={report} onChanged={() => { void refresh(); onSent() }}
                        onOpen={() => { const { payload } = message; if (payload && 'need' in payload) browse({ id: payload.bot_id, takeOver: true }) }} />
                    : message.payload?.action === 'delegate' && message.approval_id
                      ? <DelegationCard payload={message.payload} approvalId={message.approval_id}
                        report={report} onChanged={() => { void refresh(); onSent() }} />
                    : isUserExtras(message.payload) && (message.role === 'user' || Boolean(message.payload.attachments?.length))
                      ? <div className="bubble-stack">
                        <MessageExtras extras={message.payload} openFile={setOpenFile} />
                        {message.content && <div className="bubble">
                          {message.payload.source === 'voice' && <Mic size={14} className="voice-mark" aria-label="Mensagem de voz" />}
                          {withMentions(message.content, names)}
                        </div>}
                      </div>
                    : message.kind === 'watch' && message.payload && 'what' in message.payload && !('event_id' in message.payload)
                      ? <WatchProposalCard proposal={message.payload as WatchProposal} text={message.content}
                        onConfirm={async () => {
                          try {
                            await api.confirmWatch(message.id)
                            await refresh()
                            onSent()
                          } catch (error) {
                            report(error)
                          }
                        }}
                        onCancel={async () => {
                          try {
                            await api.cancelWatch(message.id)
                            await refresh()
                          } catch (error) {
                            report(error)
                          }
                        }} />
                    : message.kind === 'routine' && message.payload && 'stage' in message.payload
                      ? <RoutineCard routine={message.payload as RoutinePayload} text={message.content}
                        onConfirm={async () => {
                          try {
                            await api.confirmRoutine(message.id)
                            await refresh()
                            onSent()
                          } catch (error) {
                            report(error)
                            throw error
                          }
                        }}
                        onCancel={async () => {
                          try {
                            await api.cancelRoutine(message.id)
                            await refresh()
                          } catch (error) {
                            report(error)
                            throw error
                          }
                        }} />
                    : message.kind === 'alert' && message.payload && 'event_id' in message.payload
                      ? <AlertCard alert={message.payload as AlertPayload} botName={message.bot_name ?? bot.name}
                        onDecide={async status => {
                          try {
                            await api.decideAlert((message.payload as AlertPayload).event_id, status)
                            await refresh()
                            onSent()
                          } catch (error) {
                            report(error)
                          }
                        }} />
                    : message.kind === 'status'
                    ? <StatusLine text={message.content} live={index === messages.length - 1 && (working === 'send' || serverBusy || !!bot.working)} />
                    : message.payload?.action === 'suggest_bot'
                      ? <BotSuggestion suggestion={message.payload} onOpen={openBot} onCreate={async profile => {
                        try {
                          const created = await api.createSuggestedBot(message.id, profile)
                          onBotCreated(created)
                        } catch (error) {
                          report(error)
                        }
                      }} />
                    : message.kind === 'result' && message.payload && 'rows' in message.payload
                      ? <ResultCard result={message.payload} summary={message.content}
                        onRoutine={async minutes => {
                          const action = message.payload?.action === 'check_campaign_failures' ? 'check_campaign_failures' : 'check_missing_leads'
                          try {
                            await api.createRoutine(botId, action, minutes)
                            await refresh()
                            onSent()
                          } catch (error) {
                            report(error)
                            throw error
                          }
                        }} />
                      : message.kind === 'approval' && message.payload?.action === 'create_followup_tasks' && message.approval_id
                        ? <ApprovalCard approval={message.payload} status={message.approval_status ?? 'pending'} text={message.content}
                          onDecide={async decision => {
                            try {
                              await api.decide(message.approval_id!, decision)
                              await refresh()
                              onSent()
                            } catch (error) {
                              report(error)
                            }
                          }} />
                        : isBuiltin(message.payload)
                          ? <div className="bubble-stack builtin-stack">
                            <div className="bubble"><ReplyText text={message.content} /></div>
                            <BuiltinOutput payload={message.payload} />
                          </div>
                        : message.payload && 'econ' in message.payload
                          ? <div className="bubble-stack econ-stack">
                            <div className="bubble"><ReplyText text={message.content} /></div>
                            <span className="econ-badge" title={message.payload.reason ? `Modo econômico: ${message.payload.reason}` : 'Modo econômico'}>
                              <Leaf size={12} /> Modo econômico
                            </span>
                          </div>
                          : <div className="bubble">
                            {message.payload && 'source' in message.payload && message.payload.source === 'voice' && <Mic size={14} className="voice-mark" aria-label="Fala da ligação" />}
                            {message.role === 'assistant' ? <ReplyText text={message.content} /> : withMentions(message.content, names)}
                          </div>}
                  {message.proposal_id && message.run_at && <div className="proposal">
                    <div className="proposal-heading"><CalendarClock size={18} /><strong>Rechecar leads do CRM</strong></div>
                    <dl>
                      <div><dt><Clock3 size={15} /> Horário</dt><dd>{formatDate(message.run_at)}</dd></div>
                      <div><dt><UserRound size={15} /> Aviso para</dt><dd>{user.name} · {user.email}</dd></div>
                    </dl>
                    {message.task_id ? <span className="confirmed"><Check size={16} /> Agendado</span>
                      : Date.parse(message.run_at) <= clock ? <span className="muted">Prazo de confirmação encerrado</span>
                      : <div className="proposal-actions">
                        <button className="primary" disabled={!!working} onClick={() => void confirm(message.proposal_id!)}>{working === message.proposal_id ? 'Agendando…' : 'Agendar'}</button>
                        <button className="secondary" disabled={!!working} onClick={() => { setDraft('Muda o horário para '); input.current?.focus() }}>Editar antes</button>
                      </div>}
                  </div>}
                  {message.payload && 'edited' in message.payload && message.payload.edited
                    && <small className="message-edited">Editada</small>}
                </ChatMessageArticle>
                {turnStepsOf(message).length > 0 && <TurnSteps steps={turnStepsOf(message)} />}
                </MessageBoundary>
              </div>)}
              {stream && <div className="message-group">
                <article className="message assistant kind-text streaming" aria-label={`${bot.name} está respondendo`}>
                  <div className="bubble"><Markdown text={stream} /><span className="stream-cursor" aria-hidden="true" /></div>
                </article>
              </div>}
              {(working === 'send' || serverBusy) && !stream && messages.at(-1)?.kind !== 'status' && <div className="typing-row" role="status">
                <div className="typing" aria-label={`${bot.name} está escrevendo`}><span /><span /><span /></div>
                {step && <span className="typing-step">{step}</span>}
              </div>}
              {!working && !serverBusy && !browserBusy && (webSearchOffer || suggestedReplies.length > 0)
                && <div className="suggestion-chips" aria-label="Próximos passos sugeridos">
                {webSearchOffer && <button type="button" className="suggestion-chip web-search-chip"
                  onClick={() => void searchFromOffer(webSearchOffer)}><Globe aria-hidden="true" size={15} /> Buscar na web</button>}
                {suggestedReplies.map(text => <button key={text} className="suggestion-chip" onClick={() => void send(text)}>{text}</button>)}
              </div>}
            </div>
          </>}
      </div>
    </div>
    {routineDraft && <RoutineDialog goal={routineDraft} bots={isPrimary ? delegates : [bot, ...delegates]}
      close={() => setRoutineDraft(undefined)} onCreate={async input => {
        await api.createGoalRoutine(input)
        onSent()
      }} />}
    {messageMenu && <MessageMenu anchor={messageMenu} dismiss={dismissMessageMenu}
      schedule={isPrimary && !delegates.length ? undefined : () => {
        setRoutineDraft(messageMenu.message.content.trim())
        dismissMessageMenu()
      }}
      copy={() => void copy(messageMenu)} edit={() => { setEditing(messageMenu.message); dismissMessageMenu() }} />}
    {editing && <EditMessageDialog key={editing.id} message={editing} close={() => setEditing(null)}
      save={content => resend(editing.id, content)} />}
    {clearOpen && <ClearContextDialog close={() => setClearOpen(false)} clear={clearContext} />}
    <div className="composer-area">
      {context && <ContextMeter context={context} disabled={working === 'send'} clear={() => setClearOpen(true)}
        compact={() => void compactContext()} />}
      {copied && <p className="chat-copy-feedback" role="status">Texto copiado</p>}
      {creditNotice && creditHidden !== creditNotice && <div className={`credit-banner mode-${credit?.mode}`} role="status">
        <Leaf size={15} /><span>{creditNotice}</span>
        <button className="icon-button" aria-label="Fechar aviso" onClick={() => setCreditHidden(creditNotice)}><X size={14} /></button>
      </div>}
      {suggestions.length > 0 && <ul className="mention-menu" role="listbox" aria-label="Chamar um bot">
        {suggestions.map((member, position) => <li key={member.id} role="option" aria-selected={position === Math.min(picked, suggestions.length - 1)}>
          <button type="button" onMouseDown={event => event.preventDefault()} onClick={() => pick(member)}>
            <Creature shape={member.shape} color={member.color} size={22} /><strong>{member.name}</strong>
            <small>{member.id === HANNI.id ? 'Sua assistente' : focuses[member.focus].label}</small>
          </button>
        </li>)}
      </ul>}
      {ready && messages.length > 0 && !draft.trim() && <div className="magic-chips" role="group" aria-label="Ações rápidas">
        {quickActions(bot, isPrimary).map(({ icon: Icon, title, content, agent, web }) => <button key={title} type="button"
          className="magic-chip" disabled={!!working}
          onClick={() => void send(content, true, undefined, { agent, web })}>
          <Icon size={14} /><span>{title}</span>
        </button>)}
      </div>}
      {plusOpen && <PlusMenu bot={bot} isPrimary={isPrimary} status={browserStatus} agent={agentMode} plugins={plugins}
        onImages={() => { setPlusOpen(false); imagePicker.current?.click() }}
        onCreateImage={() => { setPlusOpen(false); setDraft('Crie uma imagem de '); requestAnimationFrame(() => input.current?.focus()) }}
        onEditImage={() => { setPlusOpen(false); setDraft('Edite esta imagem: '); imagePicker.current?.click(); requestAnimationFrame(() => input.current?.focus()) }}
        onFiles={() => { setPlusOpen(false); filePicker.current?.click() }}
        onDelegate={delegates.length ? () => { setPlusOpen(false); setDelegating(true) } : undefined}
        onAgent={() => setAgentMode(value => !value)}
        onPlugin={togglePlugin}
        onClose={() => setPlusOpen(false)} />}
      {delegating && <DelegationDialog bots={delegates} botId={botId} text={draft}
        close={() => setDelegating(false)} created={() => {
          setDelegating(false)
          setDraft('')
          void refresh()
          onSent()
        }} />}
      <input ref={imagePicker} type="file" hidden multiple accept={IMAGE_ACCEPT} onChange={event => { if (event.target.files) uploads.add(event.target.files); event.target.value = '' }} />
      <input ref={filePicker} type="file" hidden multiple accept={FILE_ACCEPT} onChange={event => { if (event.target.files) uploads.add(event.target.files); event.target.value = '' }} />
      <form className={`composer ${dragging ? 'dragging' : ''} ${agentMode ? 'agent-on' : ''} ${recording ? 'voice-on' : ''}`} onSubmit={submit}
        onDragOver={event => { if (event.dataTransfer.types.includes('Files')) { event.preventDefault(); setDragging(true) } }}
        onDragLeave={() => setDragging(false)}
        onDrop={event => { event.preventDefault(); setDragging(false); if (event.dataTransfer.files.length) uploads.add(event.dataTransfer.files) }}>
        <ComposerExtras openFile={setOpenFile} files={uploads.files} plugins={plugins} appName={appName} agent={agentMode}
          onRemoveFile={uploads.remove} onRemovePlugin={togglePlugin} onAgentOff={() => setAgentMode(false)} />
        <button type="button" className={`composer-plus ${plusOpen ? 'open' : ''}`} title="Adicionar fotos, arquivos e plugins" aria-label="Adicionar fotos, arquivos e plugins"
          aria-haspopup="menu" aria-expanded={plusOpen} onClick={() => setPlusOpen(value => !value)}><Plus size={18} /></button>
        <textarea ref={input} aria-label="Mensagem" placeholder={`Mensagem para ${bot.name}`} rows={1} enterKeyHint="send" maxLength={2000} value={draft}
          onChange={event => { setDraft(event.target.value); setCaret(event.target.selectionStart); setPicked(0); setMenuClosed(false) }}
          onPaste={event => { if (event.clipboardData.files.length) { event.preventDefault(); uploads.add(event.clipboardData.files) } }}
          onSelect={event => setCaret(event.currentTarget.selectionStart)} onKeyDown={onKeyDown} />
        {serverBusy || browserBusy || working === 'stop'
          ? <button type="button" className="secondary send-button stop-button" disabled={working === 'stop'}
            title={browserBusy ? 'Parar pesquisa' : 'Parar resposta'} aria-label={browserBusy ? 'Parar pesquisa' : 'Parar resposta'}
            onClick={() => void stop()}><Square size={15} fill="currentColor" /></button>
          : voice?.enabled && (recording || !canSend)
          ? <VoiceInput config={voice} botId={botId} disabled={!!working || !ready || uploading} report={report}
            onActive={setRecording} onText={text => void send(text, true, 'voice')} />
          : <button className="primary send-button" disabled={!canSend || !!working || serverBusy || !ready} title="Enviar" aria-label="Enviar mensagem"><ArrowUp size={19} /></button>}
        <div className="composer-modes" role="group" aria-label="Opções desta mensagem">
          <button type="button" aria-pressed={thinking} disabled={working === 'send'}
            title="Pedir raciocínio ao modelo nesta mensagem" onClick={() => setThinking(value => !value)}>
            <Brain size={16} aria-hidden="true" /> Pensar
          </button>
          <button type="button" aria-pressed={searchMode === 'web'} disabled={working === 'send'}
            title="Pesquisar na web antes de responder" onClick={() => setSearchMode(value => value === 'web' ? undefined : 'web')}>
            <Globe size={16} aria-hidden="true" /> Buscar na web
          </button>
          <button type="button" aria-pressed={searchMode === 'research'} disabled={working === 'send'}
            title="Investigar em várias fontes e gerar um relatório" onClick={() => setSearchMode(value => value === 'research' ? undefined : 'research')}>
            <Search size={16} aria-hidden="true" /> Pesquisa profunda
          </button>
        </div>
      </form>
    </div>
  </section>
}

const statuses = { pending: 'Pendente', completed: 'Concluída', failed: 'Falhou', cancelled: 'Cancelada' }

const routineTitles: Record<RoutineAction, string> = {
  check_campaign_failures: 'Disparos que falharam',
  check_missing_leads: 'Leads fora do CRM',
  check_computer: 'Conferência do computador',
  run_goal: 'Rotina do bot',
}

function every(minutes: number) {
  return intervals.find(option => option.minutes === minutes)?.label ?? `A cada ${minutes} min`
}

function routineTitle(routine: Routine) {
  if (routine.action === 'run_goal') return routine.goal
  if (routine.action === 'check_computer') return `Conferir ${checkTargetLabel(routine.target)} no computador`
  return routineTitles[routine.action]
}

function TasksView({ tasks, ready, busy, cancel, followups, routines, toggle, bots, createRoutine, runRoutine, deleteRoutine }: {
  tasks: Task[]; ready: boolean; busy: string; cancel: (id: string) => void;
  followups: Followup[]; routines: Routine[]; toggle: (id: string, active: boolean) => void;
  bots: Bot[]; createRoutine: (input: RoutineGoalInput) => Promise<void>;
  runRoutine: (id: string) => void; deleteRoutine: (routine: Routine) => void;
}) {
  return <div className="list-page">
    <h1>Tarefas</h1><p className="page-intro">O que seus bots fizeram depois do seu OK, as rotinas e as checagens agendadas.</p>
    <h2 className="section-title">Criadas no CRM</h2>
    {followups.length === 0 ? <p className="muted section-empty">Nenhuma ainda. Aprove um card de tarefas no chat.</p>
      : <ul className="item-list">{followups.map(item => <li key={item.id} className="list-item">
        <span className="item-icon"><Check size={19} /></span>
        <div className="item-body"><h2>{item.title}</h2><p>{item.lead_name} · {item.lead_id}{item.bot_name ? ` · preparada por ${item.bot_name}` : ''} · {formatDate(item.created_at)}</p></div>
      </li>)}</ul>}
    <h2 className="section-title">Rotinas</h2>
    <p className="muted section-empty">Trabalhos que os bots repetem sozinhos, mesmo com o app fechado: notícias, pesquisas, resumos. Peça no chat do bot (“me manda as notícias de IA todo dia às 8h”) ou crie aqui.</p>
    <RoutineForm bots={bots} onCreate={createRoutine} />
    {routines.length === 0 ? <p className="muted section-empty">Nenhuma rotina ainda.</p>
      : <ul className="item-list">{routines.map(routine => <li key={routine.id} className="list-item">
        <span className="item-icon"><Repeat size={19} /></span>
        <div className="item-body">
          <h2>{routineTitle(routine)}{routine.bot_name ? ` · ${routine.bot_name}` : ''}</h2>
          <p>{routine.action === 'run_goal' ? scheduleLabel(routine.interval_minutes, routine.at) : every(routine.interval_minutes)} · {routine.active ? `próxima ${formatDate(routine.next_run_at)}` : 'pausada'}{routine.last_run_at ? ` · última ${formatDate(routine.last_run_at)}` : ''}</p>
          {routine.last_error && <p className="task-error">{routine.last_error}</p>}
        </div>
        <div className="item-actions routine-actions">
          {routine.action === 'run_goal' && <button className="secondary" disabled={!!busy} onClick={() => runRoutine(routine.id)}>
            <Play size={14} /> Rodar agora
          </button>}
          <button className="secondary" disabled={!!busy} onClick={() => toggle(routine.id, !routine.active)}>
            {routine.active ? <><Pause size={14} /> Pausar</> : <><Play size={14} /> Retomar</>}
          </button>
          <button className="text-button danger-text" disabled={!!busy} aria-label="Apagar rotina" title="Apagar rotina" onClick={() => deleteRoutine(routine)}>
            <Trash2 size={14} />
          </button>
        </div>
      </li>)}</ul>}
    <h2 className="section-title">Checagens agendadas</h2>
    {!ready ? <p className="loading">Carregando tarefas…</p> : tasks.length === 0
      ? <Empty icon={<ListChecks size={23} />} title="Nenhuma tarefa ainda">Peça uma nova checagem na conversa e confirme o agendamento.</Empty>
      : <ul className="item-list">{tasks.map(task => <li key={task.id} className="list-item">
        <span className="item-icon"><CalendarClock size={20} /></span>
        <div className="item-body">
          <h2>Rechecar leads do CRM</h2>
          <p>{task.status === 'pending' ? 'Próxima execução' : 'Horário agendado'} · {formatDate(task.run_at)}</p>
          {task.finished_at && <p>Execução finalizada · {formatDate(task.finished_at)}</p>}
          {task.missing_count !== null && <p>{task.missing_count === 0 ? 'Sem pendências. Nenhum aviso enviado.' : `Leads pendentes · ${task.missing_count}`}</p>}
          {task.error && <p className="task-error">{task.error}</p>}
        </div>
        <div className="item-actions"><span className={`status ${task.status}`}>{statuses[task.status]}</span>
          {task.status === 'pending' && <button className="secondary" disabled={!!busy} onClick={() => cancel(task.id)}>{busy === task.id ? 'Cancelando…' : 'Cancelar tarefa'}</button>}
        </div>
      </li>)}</ul>}
  </div>
}

function NoticesView({ notices, ready, busy, read }: {
  notices: Notice[]; ready: boolean; busy: string; read: (id: string) => void;
}) {
  return <div className="list-page">
    <h1>Notificações</h1><p className="page-intro">Aqui aparecem os avisos de checagens agendadas.</p>
    <PushSettings />
    {!ready ? <p className="loading">Carregando notificações…</p> : notices.length === 0
      ? <Empty icon={<Bell size={23} />} title="Tudo em dia">Quando uma tarefa encontrar leads pendentes, o ZaiZai avisa você aqui.</Empty>
      : <ul className="item-list">{notices.map(notice => <li key={notice.id} className={`list-item ${notice.read_at ? '' : 'unread'}`}>
        <span className="item-icon"><Bell size={19} /></span>
        <div className="item-body"><h2>Checagem de leads</h2><p><time dateTime={notice.created_at}>{formatDate(notice.created_at)}</time></p><p className="notice-content">{notice.content}</p></div>
        {!notice.read_at && <button className="secondary" disabled={!!busy} onClick={() => read(notice.id)}>{busy === notice.id ? 'Salvando…' : 'Marcar como lida'}</button>}
      </li>)}</ul>}
  </div>
}

const DOZE_AFTER = 15 * 60_000

// O humor do bichinho: espanto quando algo deu errado ou um vigia achou urgência,
// rosto focado trabalhando, feliz com novidade, de olho quando vigia algo e dormindo parado.
function moodOf(bot: Bot, now: number): Mood {
  if (bot.alarmed) return 'alarmed'
  if (bot.working) return 'working'
  if (bot.unread) return 'happy'
  if (bot.watching) return 'watching'
  const last = bot.last_at ? Date.parse(bot.last_at) : NaN
  if (Number.isNaN(last)) return bot.id === HANNI.id ? 'awake' : 'sleeping'
  return now - last > DOZE_AFTER ? 'sleeping' : 'awake'
}

function useNow(every = 60_000) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), every)
    return () => window.clearInterval(timer)
  }, [every])
  return now
}

function statusLabel(bot: Bot) {
  if (bot.alarmed) return 'Algo precisa da sua atenção'
  if (bot.working) return 'Trabalhando…'
  if (bot.needs_you) return 'Precisa de você'
  return null
}

function StatusBadge({ bot }: { bot: Bot }) {
  if (bot.working) return <span className="badge working" aria-label="Trabalhando"><i /><i /><i /></span>
  if (bot.needs_you) return <span className="badge needs" aria-label="Precisa de você" />
  if (bot.unread) return <span className="badge unread" aria-label={`${bot.unread} novas`}>{bot.unread > 9 ? '9+' : bot.unread}</span>
  return null
}

/** Troca de modelo na própria conversa: um chip no topo que abre os três níveis. */
function ModelSwitch({ tier, onChange }: { tier: ModelTier; onChange: (tier: ModelTier) => void }) {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const away = (event: PointerEvent) => { if (!box.current?.contains(event.target as Node)) setOpen(false) }
    const escape = (event: globalThis.KeyboardEvent) => { if (event.key === 'Escape') setOpen(false) }
    document.addEventListener('pointerdown', away)
    document.addEventListener('keydown', escape)
    return () => { document.removeEventListener('pointerdown', away); document.removeEventListener('keydown', escape) }
  }, [open])
  return <div className="model-switch" ref={box}>
    <button className={`model-chip ${tier}`} aria-haspopup="menu" aria-expanded={open} title="Trocar o modelo"
      onClick={() => setOpen(value => !value)}><Cpu size={14} /><span>{modelTiers[tier].label}</span><ChevronDown size={13} /></button>
    {open && <div className="model-menu" role="menu" aria-label="Modelo">
      {tierOptions.map(option => <button key={option} role="menuitemradio" aria-checked={option === tier}
        className={option === tier ? 'checked' : ''} onClick={() => { setOpen(false); if (option !== tier) onChange(option) }}>
        <span><strong>{modelTiers[option].label}</strong><small>{modelTiers[option].hint}</small></span>
        {option === tier && <Check size={15} />}
      </button>)}
    </div>}
  </div>
}

/** Menu da conta: escondido no rodapé do menu lateral, abre por cima com os atalhos e o Sair. */
function RailMenu({ page, unread, alerts, user, busy, openPage, logout }: {
  page: Page | null; unread: number; alerts: number; user: User; busy: boolean;
  openPage: (page: Page) => void; logout: () => void;
}) {
  const [menuOpen, setMenuOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!menuOpen) return
    const away = (event: PointerEvent) => { if (!box.current?.contains(event.target as Node)) setMenuOpen(false) }
    const escape = (event: globalThis.KeyboardEvent) => { if (event.key === 'Escape') setMenuOpen(false) }
    document.addEventListener('pointerdown', away)
    document.addEventListener('keydown', escape)
    return () => { document.removeEventListener('pointerdown', away); document.removeEventListener('keydown', escape) }
  }, [menuOpen])
  const go = (key: Page) => { setMenuOpen(false); openPage(key) }
  const pending = unread + alerts
  const links = [
    ['profile', UserRound], ['marketplace', Store], ['biblioteca', FolderOpen], ['tasks', ListChecks], ['notifications', Bell], ['watches', Radar], ['integrations', Plug], ['usage', Gauge],
  ] as const
  return <div className="rail-account" ref={box}>
    {menuOpen && <div className="rail-menu" role="menu" aria-label="Menu da conta">
      <span className="rail-menu-email">{user.email}</span>
      {links.map(([key, Icon]) =>
        <button key={key} role="menuitem" className={`rail-link ${page === key ? 'active' : ''}`} onClick={() => go(key)}>
          <Icon size={16} /><span>{pages[key]}</span>{key === 'notifications' && unread > 0 && <span className="count">{unread}</span>}
          {key === 'watches' && alerts > 0 && <span className="count alert-count" aria-label={`${alerts} alertas urgentes`}>{alerts}</span>}
        </button>)}
      {(user.role === 'admin' || user.platform_admin) && <hr />}
      {user.role === 'admin' && <button role="menuitem" className={`rail-link ${page === 'workspace' ? 'active' : ''}`}
        onClick={() => go('workspace')}><ShieldCheck size={16} /><span>Workspace</span></button>}
      {user.platform_admin && <button role="menuitem" className={`rail-link ${page === 'platform' ? 'active' : ''}`}
        onClick={() => go('platform')}><Crown size={16} /><span>Plataforma</span></button>}
      {user.platform_admin && <button role="menuitem" className="rail-link"
        onClick={() => { setMenuOpen(false); localStorage.removeItem(PICKED_COMPANY); window.location.assign('/') }}>
        <Building2 size={16} /><span>Trocar de empresa</span></button>}
      <hr />
      <button role="menuitem" className="rail-link" disabled={busy} onClick={() => { setMenuOpen(false); logout() }}>
        <LogOut size={16} /><span>Sair</span></button>
    </div>}
    <button className={`rail-user ${menuOpen ? 'open' : ''}`} aria-haspopup="menu" aria-expanded={menuOpen} onClick={() => setMenuOpen(value => !value)}>
      <span className="avatar">{user.name.slice(0, 2).toUpperCase()}{pending > 0 && <span className="rail-user-dot" aria-label={`${pending} avisos`} />}</span>
      <span className="rail-user-name" title={user.company}>{user.name}<small>{user.company}</small></span>
      <ChevronUp size={16} className="rail-user-chevron" />
    </button>
  </div>
}

function BotRail({ bots, active, page, unread, alerts, user, busy, open, openPage, hatch, logout, close, openActions }: {
  bots: Bot[]; active: string | null; page: Page | null; unread: number; alerts: number; user: User; busy: boolean;
  open: (id: string) => void; openPage: (page: Page) => void; hatch: () => void; logout: () => void; close: () => void;
  openActions: (event: MouseEvent<HTMLButtonElement>, bot: Bot) => void;
}) {
  const [query, setQuery] = useState('')
  const [searching, setSearching] = useState(false)
  const now = useNow()
  const filtered = bots.filter(bot => bot.name.toLowerCase().includes(query.trim().toLowerCase()))
  // O HanniBOT e os fixados ficam no topo com avatar grande; o resto vem na lista.
  const pinned = searching ? [] : filtered.filter(bot => bot.pinned)
  const rest = searching ? filtered : filtered.filter(bot => !bot.pinned)
  return <aside className="rail" aria-label="Bots e atalhos">
    <div className="rail-top">
      <button className="round-button mobile-rail-toggle" title="Voltar" aria-label="Voltar" onClick={close}><ArrowLeft size={18} /></button>
      <button className="round-button" title="Buscar bots" aria-label="Buscar bots" aria-pressed={searching}
        onClick={() => { setSearching(value => !value); setQuery('') }}><Search size={17} /></button>
      <button className="round-button" title="Chocar novo bot" aria-label="Chocar novo bot" onClick={hatch}><Plus size={18} /></button>
    </div>
    {searching && <input className="rail-search" autoFocus aria-label="Buscar bot" placeholder="Buscar bot" value={query} onChange={event => setQuery(event.target.value)} />}
    {pinned.length > 0 && <div className="rail-pinned">
      {pinned.map(bot => <button key={bot.id} className={`pinned ${active === bot.id && !page ? 'active' : ''}`} onClick={() => open(bot.id)}
        title={statusLabel(bot) ?? bot.name} onContextMenu={event => openActions(event, bot)}>
        <span className="pinned-avatar"><Creature shape={bot.shape} color={bot.color} size={54} mood={moodOf(bot, now)} />
          {bot.id === HANNI.id ? <span className="badge main" aria-label="Assistente principal"><Sparkles size={10} strokeWidth={2.6} /></span> : <StatusBadge bot={bot} />}</span><span>{bot.name}</span>
      </button>)}
    </div>}
    <ul className="rail-list">
      {rest.map(bot => <li key={bot.id}><button className={`rail-row ${active === bot.id && !page ? 'active' : ''}`} onClick={() => open(bot.id)} onContextMenu={event => openActions(event, bot)}>
        <span className="pinned-avatar"><Creature shape={bot.shape} color={bot.color} size={36} mood={moodOf(bot, now)} /><StatusBadge bot={bot} /></span>
        <span><strong>{bot.name}</strong><small className={bot.needs_you ? 'needs' : ''}>{statusLabel(bot) ?? bot.last_message ?? 'Diga oi'}</small></span>
      </button></li>)}
      {searching && filtered.length === 0 && <li className="rail-empty">Nenhum bot com esse nome.</li>}
    </ul>
    <RailMenu page={page} unread={unread} alerts={alerts} user={user} busy={busy} openPage={openPage} logout={logout} />
  </aside>
}

function Workspace({ user, onLogout, onUser, initialPage }: { user: User; onLogout: () => void; onUser: (user: User) => void; initialPage: Page | null }) {
  const [bots, setBots] = useState<Bot[] | null>(null)
  const [guideTier, setGuideTier] = useState<ModelTier>('equilibrado')
  useEffect(() => { api.guideTier().then(result => setGuideTier(result.tier)).catch(() => undefined) }, [])
  const [active, setActive] = useState(() => pushDestination(location.search).bot ?? HANNI.id)
  const [googleReturn] = useState(() => new URLSearchParams(location.search).get('plugins'))
  const [googleReason] = useState(() => new URLSearchParams(location.search).get('reason'))
  const [creditStatus, setCreditStatus] = useState<CreditStatus | null>(null)
  const [creditDismissed, setCreditDismissed] = useState(false)
  useEffect(() => {
    let alive = true
    const load = () => { api.credits().then(status => { if (alive) setCreditStatus(status) }).catch(() => undefined) }
    load()
    const timer = window.setInterval(load, 60_000)
    return () => { alive = false; window.clearInterval(timer) }
  }, [])
  const [page, setPage] = useState<Page | null>(() => googleReturn === 'connected' || googleReturn === 'failed'
    ? 'integrations' : pushDestination(location.search).notices ? 'notifications' : initialPage)
  const [railOpen, setRailOpen] = useState(false)
  // Página que já rolou um pouco: o cabeçalho ganha vidro fosco e o título pequeno aparece.
  const [scrolledView, setScrolledView] = useState<string | null>(null)
  const now = useNow()
  const stageMenu = useRef<HTMLButtonElement>(null)
  const rail = useRef<HTMLDivElement>(null)
  const [tasks, setTasks] = useState<Task[] | null>(null)
  const [notices, setNotices] = useState<Notice[] | null>(null)
  const [alerts, setAlerts] = useState(0)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [syncError, setSyncError] = useState('')
  const [hatching, setHatching] = useState(false)
  const [settings, setSettings] = useState(false)
  const voice = useVoiceConfig()
  const [calling, setCalling] = useState(false)
  const [calls, setCalls] = useState(0)
  const [botMenu, setBotMenu] = useState<BotMenuAnchor | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<Bot | null>(null)
  const dismissBotMenu = useCallback(() => setBotMenu(null), [])
  // Navegadores abertos (um por bot): ficam montados em abas para assistir a
  // dois bots trabalhando ao mesmo tempo, cada um com seu stream.
  const [browsers, setBrowsers] = useState<BrowseTarget[]>([])
  const [activeBrowser, setActiveBrowser] = useState<string | null>(null)
  const openBrowser = useCallback((target: BrowseTarget) => {
    setBrowsers(current => [...current.filter(item => item.id !== target.id), target])
    setActiveBrowser(target.id)
  }, [])
  const closeBrowser = useCallback((id: string) => {
    setBrowsers(current => current.filter(item => item.id !== id))
    setActiveBrowser(current => current === id ? null : current)
  }, [])
  const [pulse, setPulse] = useState(0)
  // Etapa em que cada bot está agora (Pensando…, Rodando código…), chega ao vivo pelo /api/events.
  const [liveSteps, setLiveSteps] = useState<Record<string, string>>({})
  const [liveText, setLiveText] = useState<Record<string, string>>({})
  const [followups, setFollowups] = useState<Followup[] | null>(null)
  const [routines, setRoutines] = useState<Routine[] | null>(null)
  const activeRef = useRef<string | null>(null)
  useEffect(() => { activeRef.current = active }, [active])

  useEffect(() => {
    const viewport = window.visualViewport
    if (!viewport) return
    // Teclado no celular: o app acompanha a área visível. No iOS o Safari ainda rola a página
    // inteira para cima ao abrir o teclado; o app fica preso ao topo da área visível (offsetTop)
    // e a rolagem do documento volta para zero, então nada sobe nem sai da tela.
    const root = document.documentElement
    function resize() {
      if (!viewport) return
      const mobile = matchMedia(mobileLayout).matches
      if (mobile && viewport.scale <= 1.01) {
        root.style.setProperty('--workspace-height', `${Math.round(viewport.height)}px`)
        root.style.setProperty('--workspace-top', `${Math.round(viewport.offsetTop)}px`)
        root.classList.toggle('keyboard-open', window.innerHeight - viewport.height > 120)
        if (window.scrollY !== 0 && viewport.offsetTop === 0) window.scrollTo(0, 0)
      } else {
        root.style.removeProperty('--workspace-height')
        root.style.removeProperty('--workspace-top')
        root.classList.remove('keyboard-open')
      }
    }
    resize()
    viewport.addEventListener('resize', resize)
    viewport.addEventListener('scroll', resize)
    return () => {
      viewport.removeEventListener('resize', resize)
      viewport.removeEventListener('scroll', resize)
      root.style.removeProperty('--workspace-height')
      root.style.removeProperty('--workspace-top')
      root.classList.remove('keyboard-open')
    }
  }, [])

  useEffect(() => {
    if (!('serviceWorker' in navigator)) return
    function open(event: MessageEvent) {
      if (event.data?.type !== 'dot:open' || typeof event.data.search !== 'string') return
      const destination = pushDestination(event.data.search)
      if (destination.notices) setPage('notifications')
      else if (destination.bot) {
        setActive(destination.bot)
        setPage(null)
      } else return
      setRailOpen(false)
      setSettings(false)
      setBrowsers([])
      setActiveBrowser(null)
      setHatching(false)
      setError('')
      setPulse(value => value + 1)
    }
    navigator.serviceWorker.addEventListener('message', open)
    return () => navigator.serviceWorker.removeEventListener('message', open)
  }, [])

  const report = useCallback((error: unknown) => {
    if (error instanceof ApiError && error.status === 401) onLogout()
    else setError(errorMessage(error))
  }, [onLogout])

  const loadBots = useCallback(async (signal?: AbortSignal) => {
    const result = await api.bots(signal)
    if (!signal?.aborted) setBots(result)
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void api.bots(controller.signal)
      .then(result => { if (!controller.signal.aborted) setBots(result) })
      .catch((error: unknown) => { if (!controller.signal.aborted) report(error) })
    return () => controller.abort()
  }, [report])

  useEffect(() => {
    const source = new EventSource('/api/events')
    let timer: number | undefined
    function refreshBots() {
      window.clearTimeout(timer)
      timer = window.setTimeout(() => void api.bots().then(setBots).catch(() => undefined), 250)
    }
    function onEvent(event: MessageEvent<string>) {
      let botId: unknown = null
      let step: unknown = null
      let busy: unknown = null
      try {
        const data: unknown = JSON.parse(event.data)
        if (typeof data === 'object' && data !== null && 'bot_id' in data) botId = data.bot_id
        if (typeof data === 'object' && data !== null && 'step' in data) step = data.step
        if (typeof data === 'object' && data !== null && 'busy' in data) busy = data.busy
      } catch {
        return
      }
      if (event.type === 'busy') {
        const key = typeof botId === 'string' ? botId : HANNI.id
        setLiveSteps(current => {
          const next = { ...current }
          if (typeof step === 'string' && busy) next[key] = step
          else delete next[key]
          return next
        })
        // Etapa ao vivo: só atualiza o texto, sem recarregar a lista de bots.
        if (typeof step === 'string') return
        // Fim da resposta: a bolha ao vivo dá lugar à mensagem gravada.
        setLiveText(current => {
          if (!(key in current)) return current
          const next = { ...current }
          delete next[key]
          return next
        })
        // Começo ou fim da resposta na conversa aberta: recarrega e confere o estado.
        if (key === activeRef.current) setPulse(value => value + 1)
      }
      if (event.type === 'bot_deleted' && typeof botId === 'string') {
        setBots(items => items?.filter(item => item.id !== botId) ?? null)
        setActive(current => current === botId ? HANNI.id : current)
        setBrowsers(current => current.filter(item => item.id !== botId))
        setActiveBrowser(current => current === botId ? null : current)
      }
      if (event.type === 'message' && (botId ?? HANNI.id) === activeRef.current) setPulse(value => value + 1)
      if (event.type === 'message') {
        const key = typeof botId === 'string' ? botId : HANNI.id
        setLiveText(current => {
          if (!(key in current)) return current
          const next = { ...current }
          delete next[key]
          return next
        })
      }
      refreshBots()
    }
    function onDelta(event: MessageEvent<string>) {
      let data: { bot_id?: string | null; text?: string }
      try {
        data = JSON.parse(event.data) as { bot_id?: string | null; text?: string }
      } catch {
        return
      }
      if (!data.text) return
      const key = typeof data.bot_id === 'string' ? data.bot_id : HANNI.id
      setLiveText(current => ({ ...current, [key]: (current[key] ?? '') + data.text }))
    }
    source.addEventListener('message', onEvent)
    source.addEventListener('busy', onEvent)
    source.addEventListener('bot_deleted', onEvent)
    source.addEventListener('delta', onDelta)
    function refreshVisible() {
      if (document.hidden) return
      setPulse(value => value + 1)
      refreshBots()
    }
    document.addEventListener('visibilitychange', refreshVisible)
    return () => {
      document.removeEventListener('visibilitychange', refreshVisible)
      window.clearTimeout(timer)
      source.close()
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    async function poll() {
      try {
        const tasksPage = page === 'tasks'
        const [nextNotices, nextTasks, nextFollowups, nextRoutines, nextWatches] = await Promise.all([
          api.notifications(controller.signal),
          tasksPage ? api.tasks(controller.signal) : Promise.resolve(null),
          tasksPage ? api.followups(controller.signal) : Promise.resolve(null),
          tasksPage ? api.routines(controller.signal) : Promise.resolve(null),
          page === 'watches' ? Promise.resolve(null) : api.watches(controller.signal),
        ])
        if (controller.signal.aborted) return
        setNotices(nextNotices)
        if (nextWatches) setAlerts(nextWatches.alerts.length)
        if (nextTasks) setTasks(nextTasks)
        if (nextFollowups) setFollowups(nextFollowups)
        if (nextRoutines) setRoutines(nextRoutines)
        setSyncError('')
      } catch (error) {
        if (controller.signal.aborted) return
        if (error instanceof ApiError && error.status === 401) onLogout()
        else setSyncError(errorMessage(error))
      }
      timer = window.setTimeout(() => void poll(), 4000)
    }
    void poll()
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [page, onLogout])

  async function act(id: string, action: () => Promise<void>) {
    setBusy(id)
    setError('')
    try {
      await action()
    } catch (error) {
      report(error)
    } finally {
      setBusy('')
    }
  }

  async function storeBot(input: BotInput, id?: string): Promise<Bot | null> {
    setBusy('bot')
    setError('')
    try {
      const saved = await api.saveBot(input, id)
      setBots(current => id
        ? (current ?? []).map(bot => bot.id === id ? { ...bot, ...saved } : bot)
        : [...(current ?? []), saved])
      return saved
    } catch (error) {
      report(error)
      return null
    } finally {
      setBusy('')
    }
  }

  function finishHatch(bot: Bot | null) {
    setHatching(false)
    setError('')
    if (bot) {
      setActive(bot.id)
      setPage(null)
      setRailOpen(false)
    }
  }

  async function chooseTier(tier: ModelTier) {
    try {
      if (isPrimary) {
        setGuideTier((await api.setGuideTier(tier)).tier)
      } else {
        const saved = await api.setBotTier(bot.id, tier)
        setBots(items => items?.map(item => item.id === saved.id ? { ...item, model_tier: saved.model_tier } : item) ?? null)
      }
    } catch (failure) {
      report(failure)
    }
  }

  async function togglePin(target: Bot) {
    setBusy('pin')
    setError('')
    try {
      await api.pinBot(target.id, !target.pinned)
      await loadBots()
    } catch (failure) {
      report(failure)
    } finally {
      setBusy('')
    }
  }

  const refreshList = useCallback(() => { void loadBots().catch(report) }, [loadBots, report])
  const unread = notices?.filter(notice => !notice.read_at).length ?? 0
  const availableBots = [HANNI, ...(bots ?? [])]
  const bot = availableBots.find(item => item.id === active) ?? HANNI
  const isPrimary = bot.id === HANNI.id

  function openBot(id: string) {
    setRailOpen(false)
    setActive(id)
    setPage(null)
    setError('')
    setSettings(false)
  }

  function showBotActions(event: MouseEvent<HTMLButtonElement>, target: Bot) {
    if (target.id === HANNI.id) return
    event.preventDefault()
    const rect = event.currentTarget.getBoundingClientRect()
    const x = event.type === 'contextmenu' && event.clientX ? event.clientX : rect.left
    const y = event.type === 'contextmenu' && event.clientY ? event.clientY : rect.bottom
    setBotMenu({ bot: target, x, y, trigger: event.currentTarget })
  }

  function removeBotFromWorkspace(botId: string) {
    setBots(items => items?.filter(item => item.id !== botId) ?? null)
    setBrowsers(current => current.filter(item => item.id !== botId))
    setActiveBrowser(current => current === botId ? null : current)
    if (active === botId) {
      setActive(HANNI.id)
      setSettings(false)
    }
    setDeleteTarget(null)
    setError('')
  }

  function openCreatedBot(created: Bot) {
    setBots(current => [...(current ?? []).filter(item => item.id !== created.id), created])
    openBot(created.id)
  }

  if (hatching) {
    return <>
      {error && <div className="hatch-error"><Feedback>{error}<button className="text-button" onClick={() => setError('')}>Fechar</button></Feedback></div>}
      <Hatch user={user} first={bots?.length === 0} save={storeBot} onFinish={finishHatch}
        onCancel={() => setHatching(false)} />
    </>
  }

  async function logoutDevice() {
    // Remove the server subscription together with the session. Keep other devices subscribed.
    const subscription = await browserSubscription().catch(() => null)
    await api.logout(subscription?.endpoint)
    onLogout()
    if (subscription) void subscription.unsubscribe().catch(() => undefined)
  }

  const shownBrowserId = activeBrowser && browsers.some(item => item.id === activeBrowser)
    ? activeBrowser : browsers[browsers.length - 1]?.id ?? null

  return <div ref={rail} className={`messenger${railOpen ? ' rail-open' : ''}`}>
    <BotRail bots={availableBots} active={active} page={page} unread={unread} alerts={alerts} user={user} busy={busy === 'logout'}
      open={openBot} openActions={showBotActions} openPage={next => { setPage(next); setRailOpen(false); setError('') }}
      close={() => {
        setRailOpen(false)
        requestAnimationFrame(() => stageMenu.current?.focus())
      }}
      hatch={() => setHatching(true)} logout={() => void act('logout', logoutDevice)} />
    <main className={`stage${scrolledView === (page ?? active) ? ' scrolled' : ''}`} onScrollCapture={event => {
      const target = event.target as HTMLElement
      if (!target.classList?.contains('list-page') && !target.classList?.contains('chat-scroll')) return
      const view = page ?? active
      setScrolledView(target.scrollTop > 24 ? view : current => (current === view ? null : current))
    }}>
      <SystemBanners user={user} />
      {creditStatus && creditStatus.mode === 'normal' && creditStatus.warning !== null && !creditDismissed && <div className="credit-alert" role="alert">
        <Gauge size={16} />
        <span>{creditStatus.warning >= 100
          ? (creditStatus.reason ?? 'Créditos esgotados.')
          : 'Créditos em 80% ou mais do limite — veja o uso antes de acabar.'}</span>
        <button type="button" className="secondary small" onClick={() => setPage('usage')}>Ver uso</button>
        <button type="button" className="icon-button" aria-label="Dispensar aviso" onClick={() => setCreditDismissed(true)}><X size={15} /></button>
      </div>}
      <header className="stage-header">
        <div className="stage-start">
          <button ref={stageMenu} className="icon-button mobile-rail-toggle" aria-label="Abrir bots e atalhos" onClick={() => {
            setRailOpen(true)
            requestAnimationFrame(() => rail.current?.querySelector<HTMLButtonElement>('.rail .mobile-rail-toggle')?.focus())
          }}><Menu size={20} />{unread > 0 && <span className="mobile-unread" />}</button>
          {page && <button className="icon-button stage-back" onClick={() => setPage(null)} aria-label="Voltar para a conversa"><ArrowLeft size={18} /></button>}
        </div>
        {page ? <span className="stage-title">{pages[page]}</span>
          : isPrimary ? <span className="bot-pill"><Creature shape={bot.shape} color={bot.color} size={22} mood={moodOf(bot, now)} /><span>{HANNI.name}</span></span>
          : <button className="bot-pill" onClick={() => setSettings(true)} title="Configurações do bot">
            <Creature shape={bot.shape} color={bot.color} size={22} mood={moodOf(bot, now)} /><span>{bot.name}</span>
          </button>}
        {!page && !isPrimary ? <div className="stage-actions">
          <ModelSwitch tier={bot.model_tier ?? 'equilibrado'} onChange={tier => void chooseTier(tier)} />
          {voice?.enabled && <button className="icon-button call-button" onClick={() => setCalling(true)} aria-label={`Ligar para ${bot.name}`} title="Ligar por voz"><Phone size={17} /></button>}
          <button className="icon-button" onClick={() => void togglePin(bot)} disabled={busy === 'pin'}
            aria-pressed={!!bot.pinned} aria-label={bot.pinned ? 'Desafixar do topo' : 'Fixar no topo'}
            title={bot.pinned ? 'Desafixar do topo' : 'Fixar no topo'}>{bot.pinned ? <PinOff size={17} /> : <Pin size={17} />}</button>
          <AgentBrowserButton key={bot.id} botId={bot.id} onOpen={() => openBrowser({ id: bot.id })} />
          <button className="icon-button" onClick={event => showBotActions(event, bot)}
            aria-label={`Opções de ${bot.name}`} title="Opções do bot" aria-haspopup="menu"
            aria-expanded={botMenu?.bot.id === bot.id}><Ellipsis size={19} /></button>
        </div> : !page ? <div className="stage-actions"><ModelSwitch tier={guideTier} onChange={tier => void chooseTier(tier)} />{voice?.enabled && <button className="icon-button call-button" onClick={() => setCalling(true)} aria-label={`Ligar para ${HANNI.name}`} title="Ligar por voz"><Phone size={17} /></button>}</div> : <span />}
      </header>
      {(error || syncError) && <div className="global-error"><Feedback>{error || syncError}<button className="text-button" onClick={() => {
        setError('')
        setSyncError('')
        if (bots === null) void loadBots().catch(report)
      }}>{bots === null ? 'Tentar novamente' : 'Fechar'}</button></Feedback></div>}
      {!page && bots === null && active !== HANNI.id && <p className="stage-loading loading">Carregando bot…</p>}
      {!page && (bots !== null || active === HANNI.id) && <BotChat key={bot.id} user={user} bot={bot} team={availableBots} report={report} browse={openBrowser}
        onSent={refreshList} pulse={pulse + calls} voice={voice} onBotCreated={openCreatedBot} openBot={openBot} railOpen={railOpen}
        step={liveSteps[active]} stream={liveText[active]} />}
      {page === 'tasks' && <TasksView tasks={tasks ?? []} ready={tasks !== null} busy={busy} followups={followups ?? []} routines={routines ?? []}
        cancel={id => void act(id, async () => { await api.cancel(id); setTasks(await api.tasks()) })}
        toggle={(id, value) => void act(id, async () => { await api.toggleRoutine(id, value); setRoutines(await api.routines()) })}
        bots={bots ?? []}
        createRoutine={async input => {
          try {
            await api.createGoalRoutine(input)
            setRoutines(await api.routines())
            refreshList()
          } catch (error) {
            report(error)
            throw error
          }
        }}
        runRoutine={id => void act(id, async () => { await api.runRoutine(id); setRoutines(await api.routines()) })}
        deleteRoutine={routine => {
          if (confirm(`Apagar a rotina “${routineTitle(routine)}”?`)) void act(routine.id, async () => { await api.deleteRoutine(routine.id); setRoutines(await api.routines()) })
        }} />}
      {page === 'notifications' && <NoticesView notices={notices ?? []} ready={notices !== null} busy={busy} read={id => void act(id, async () => { await api.read(id); setNotices(await api.notifications()) })} />}
      {page === 'watches' && <WatchesView bots={bots ?? []} onExpired={onLogout} openBot={openBot} onChange={setAlerts} />}
      {page === 'marketplace' && <Marketplace bots={bots ?? []} openBot={openCreatedBot} onExpired={onLogout} />}
      {page === 'biblioteca' && <LibraryView onExpired={onLogout} />}
      {page === 'integrations' && <IntegrationsView onExpired={onLogout} googleReturn={googleReturn} googleReason={googleReason} />}
      {page === 'usage' && <UsageView onExpired={onLogout} />}
      {page === 'profile' && <ProfileView user={user} onUser={onUser} onExpired={onLogout} />}
      {page === 'workspace' && user.role === 'admin' && <WorkspaceAdmin user={user} onExpired={onLogout} />}
      {page === 'platform' && user.platform_admin && <PlatformView user={user} onExpired={onLogout} />}
    </main>
    {calling && voice && <VoiceCall config={voice} botId={isPrimary ? undefined : bot.id} botName={isPrimary ? HANNI.name : bot.name}
      avatar={<Creature shape={bot.shape} color={bot.color} size={96} mood="awake" />}
      onClose={saved => { setCalling(false); if (saved) { setCalls(value => value + 1); refreshList() } }} />}
    {botMenu && <BotActionsMenu anchor={botMenu} dismiss={dismissBotMenu}
      settings={() => { openBot(botMenu.bot.id); setSettings(true); dismissBotMenu() }}
      moveTargets={availableBots.filter(item => item.id !== botMenu.bot.id && item.id !== HANNI.id)}
      onMove={target => {
        const from = botMenu.bot
        dismissBotMenu()
        void act('move', async () => {
          await api.moveConversation(from.id, target.id)
          setBots(await api.bots())
          openBot(target.id)
        })
      }}
      remove={() => { setDeleteTarget(botMenu.bot); dismissBotMenu() }} />}
    {deleteTarget && <DeleteBotDialog key={deleteTarget.id} bot={deleteTarget}
      close={() => setDeleteTarget(null)} deleted={() => removeBotFromWorkspace(deleteTarget.id)} />}
    {settings && !isPrimary && <BotSettings key={bot.id} bot={bot} saving={busy === 'bot'} save={async (input, id) => (await storeBot(input, id)) !== null}
      onAutonomyChange={enabled => setBots(items => items?.map(item => item.id === bot.id ? { ...item, external_autonomy: enabled } : item) ?? null)}
      onComputerAccessChange={enabled => setBots(items => items?.map(item => item.id === bot.id ? { ...item, computer_enabled: enabled } : item) ?? null)}
      openIntegrations={() => { setSettings(false); setPage('integrations') }} close={() => setSettings(false)} />}
    {browsers.length > 1 && <div className="browser-tabbar" role="tablist" aria-label="Navegadores abertos">
      {browsers.map(entry => {
        const entryBot = availableBots.find(item => item.id === entry.id)
        return entryBot ? <span key={entry.id} className={`browser-tab-chip ${entry.id === shownBrowserId ? 'active' : ''}`}>
          <button type="button" role="tab" aria-selected={entry.id === shownBrowserId}
            onClick={() => setActiveBrowser(entry.id)}><BotAvatar name={entryBot.name} color={entryBot.color} />{entryBot.name}</button>
          <button type="button" className="browser-tab-close" aria-label={`Fechar navegador de ${entryBot.name}`}
            onClick={() => closeBrowser(entry.id)}><X size={13} /></button>
        </span> : null
      })}
    </div>}
    {browsers.map(entry => {
      const entryBot = availableBots.find(item => item.id === entry.id)
      return entryBot && entryBot.id !== HANNI.id ? <div key={entry.id} hidden={entry.id !== shownBrowserId}>
        <BrowserPanel bot={entryBot} takeOver={entry.takeOver} onClose={() => closeBrowser(entry.id)} />
      </div> : null
    })}
  </div>
}

export function App() {
  const [user, setUser] = useState<User | null | undefined>(undefined)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [invite, setInvite] = useState(() => new URLSearchParams(location.hash.slice(1)).get('convite'))
  const [confirmation, setConfirmation] = useState(() => new URLSearchParams(location.hash.slice(1)).get('cadastro'))
  const [resetToken, setResetToken] = useState(() => new URLSearchParams(location.hash.slice(1)).get('redefinir'))
  const [pairCode, setPairCode] = useState<string | null>(() => {
    const params = new URLSearchParams(location.search)
    if (location.pathname.startsWith('/desktop-pair')) return params.get('code') || params.get('pair') || ''
    return params.get('pair') || null
  })
  const [recovering, setRecovering] = useState(false)
  const [signup, setSignup] = useState<SignupMode | null>(null)
  const [newWorkspace, setNewWorkspace] = useState(false)
  const [companies, setCompanies] = useState<MyCompany[] | null>(null)
  const [showPicker, setShowPicker] = useState(false)
  const [pickerError, setPickerError] = useState('')
  // Um 401 pode ser só o acesso de 1 h a outra empresa que venceu: pergunta de novo quem é a
  // pessoa e só mostra a tela de senha se o login dela também acabou.
  const logout = useCallback(() => { setUser(undefined); setNewWorkspace(false); setAttempt(value => value + 1) }, [])

  useEffect(() => {
    if (invite || confirmation || resetToken) return
    const controller = new AbortController()
    void api.me(controller.signal).then(setUser).catch(error => {
      if (controller.signal.aborted) return
      if (error instanceof ApiError && error.status === 401) setUser(null)
      else setError(errorMessage(error))
    })
    return () => controller.abort()
  }, [attempt, invite, confirmation, resetToken])

  useEffect(() => {
    if (!user || localStorage.getItem(PICKED_COMPANY) === user.company_id) return
    const controller = new AbortController()
    void api.myCompanies(controller.signal).then(({ companies: all }) => {
      if (controller.signal.aborted) return
      setCompanies(all)
      if (all.length > 1) setShowPicker(true)
    }).catch(() => undefined)
    return () => controller.abort()
  }, [user])

  async function pickCompany(company: MyCompany) {
    if (!user) return
    setPickerError('')
    try {
      if (company.company_id === user.company_id && company.user_id === user.id) {
        localStorage.setItem(PICKED_COMPANY, user.company_id ?? '')
        setShowPicker(false)
        return
      }
      if (company.user_id) await api.switchCompany(company.company_id)
      else await api.platformCompanyAccess(company.company_id)
      localStorage.setItem(PICKED_COMPANY, company.company_id)
      window.location.assign('/')
    } catch (error) {
      setPickerError(errorMessage(error))
    }
  }

  useEffect(() => {
    if (user || invite || confirmation || !('serviceWorker' in navigator)) return
    function remember(event: MessageEvent) {
      if (event.data?.type !== 'dot:open' || typeof event.data.search !== 'string') return
      const destination = pushDestination(event.data.search)
      const url = new URL(location.href)
      if (destination.notices) {
        url.searchParams.delete('bot')
        url.searchParams.set('page', 'notifications')
      } else if (destination.bot) {
        url.searchParams.delete('page')
        url.searchParams.set('bot', destination.bot)
      } else return
      window.history.replaceState(null, '', url)
    }
    navigator.serviceWorker.addEventListener('message', remember)
    return () => navigator.serviceWorker.removeEventListener('message', remember)
  }, [user, invite, confirmation])

  function leaveInvitation() {
    window.history.replaceState(null, '', location.pathname + location.search)
    setInvite(null)
    setConfirmation(null)
    setResetToken(null)
  }

  if (resetToken) return <ResetPassword token={resetToken} onExit={leaveInvitation}
    onDone={() => { leaveInvitation(); setUser(null) }} />
  if (confirmation) return <ConfirmRegistration token={confirmation} onExit={leaveInvitation}
    onAccept={accepted => { setNewWorkspace(true); setUser(accepted); leaveInvitation() }} />
  if (invite) return <InvitationView token={invite} onExit={leaveInvitation}
    onAccept={accepted => { setUser(accepted); leaveInvitation() }} />

  if (user === undefined) return <main className="login-shell stand-by"><DotMark />{error
    ? <><Feedback>{error}</Feedback><button className="secondary" onClick={() => { setError(''); setAttempt(value => value + 1) }}><CircleHelp size={16} /> Tentar novamente</button></>
    : <p role="status">Abrindo o ZaiZai…</p>}</main>
  if (user === null) {
    if (recovering) return <RequestPasswordRecovery onExit={() => setRecovering(false)} />
    if (signup === 'local') return <ConfirmRegistration onExit={() => setSignup(null)}
      onAccept={accepted => { setNewWorkspace(true); setUser(accepted); setSignup(null) }} />
    if (signup === 'access') return <RequestAccess onExit={() => setSignup(null)} />
    if (signup === 'email') return <RequestRegistration onExit={() => setSignup(null)} />
    if (signup === 'invite') return <InviteOnlyRegistration onExit={() => setSignup(null)} />
    return <LoginView onLogin={setUser} onSignup={setSignup} onForgot={() => setRecovering(true)} />
  }
  if (user.must_change_password) return <PasswordGate user={user} onDone={setUser} onLogout={logout} />
  if (pairCode !== null) return <DesktopPairView code={pairCode} onDone={() => {
    window.history.replaceState(null, '', '/')
    setPairCode(null)
  }} />
  if (showPicker && companies) return <CompanyPicker user={user} companies={companies} error={pickerError}
    onPick={company => void pickCompany(company)}
    onDismiss={() => { localStorage.setItem(PICKED_COMPANY, user.company_id ?? ''); setShowPicker(false) }} />
  return <Workspace key={user.id} user={user} onLogout={logout} onUser={setUser} initialPage={newWorkspace ? 'workspace' : null} />
}
