import { openSpace, rememberSpace } from './openSpace'
export type PlanStatus = 'trial' | 'active' | 'past_due' | 'cancelled'; export interface User {
  id: string
  company_id?: string
  company: string
  email: string
  name: string
  role: WorkspaceRole
  allow_external_ai: boolean
  platform_admin?: boolean
  impersonated_by?: string | null
  home_company_id?: string | null
  active_company_id?: string | null
  /** Super admin acessando outra empresa por sessão temporária. */
  company_access?: boolean
  /** Entrou com senha temporária do administrador: precisa criar a própria. */
  must_change_password?: boolean
  closed?: boolean; plan_status?: PlanStatus; trial_ends_at?: string | null; payment_link?: string; has_team?: boolean; person_id?: string | null; space?: { id: string; name: string; can_manage: boolean } | null // espaço aberto: id é o do espaço
}

export type WorkspaceRole = 'admin' | 'member'

export interface WorkspaceMember {
  id: string
  name: string
  email: string
  role: WorkspaceRole
  enabled: boolean
}

export interface WorkspaceInvite {
  id: string
  email: string
  role: WorkspaceRole
  expires_at: string
  status: 'pending' | 'accepted' | 'revoked' | 'expired'
}

export interface PlanLimits {
  plan: string
  label: string
  monthly_credits: number
  bots: number
  users: number | null
  machines: number
  extra_bots: number
  extra_seats: number
  extra_machines: number
}

export interface WorkspaceInfo {
  name: string
  allow_external_ai: boolean
  plan?: string
  plan_limits?: PlanLimits
  usage?: { users: number; bots: number }
  members: WorkspaceMember[]
  invitations: WorkspaceInvite[]
  audit: { id: number; actor: string | null; created_at: string; action: string; subject: string }[]
}

export interface InviteDetails {
  company: string
  email: string
  role: WorkspaceRole
  expires_at: string
}

export interface Message {
  id: number
  role: 'assistant' | 'user'
  bot_name: string | null
  content: string
  created_at: string
  proposal_id: string | null
  run_at: string | null
  task_id: string | null
  kind?: MessageKind
  payload?: ResultPayload | ApprovalPayload | DelegationPayload | BotSuggestion | BrowsePayload | UserExtras | EconPayload | WatchProposal | AlertPayload | McpCallPayload | InstallMcpPayload | DevPayload | RoutinePayload | BuiltinPayload | ReplyPayload | MemoryProposalPayload | ShowCardPayload | AccessPayload | BrowsePermissionPayload | { action: 'first_steps'; bot_id: string } | import('./goalsApi').GoalPayload | import('./goalsApi').NoticePayload | import('./customersApi').FollowupPayload | null
  approval_id?: string | null
  approval_status?: ApprovalStatus | null
}

export type MessageKind = 'text' | 'status' | 'result' | 'approval' | 'bot_suggestion' | 'browse' | 'watch' | 'alert' | 'mcp' | 'dev' | 'routine'

export interface Attachment {
  id: string
  name: string
  mime: string
  size: number
  created_at?: string
  origin?: 'generated' | 'sent' | null
  bot_name?: string | null
}

/** O que acompanhou a mensagem da pessoa: anexos, plugins e o modo agente. */
export interface UserExtras {
  action?: never
  attachments?: Attachment[]
  plugins?: string[]
  agent?: boolean
  source?: 'voice'
  edited?: boolean; author?: string
}

export type BrowseStatus = 'queued' | 'running' | 'paused' | 'done' | 'partial' | 'ask' | 'stopped' | 'limit' | 'error'

/** Card do modo agente: o bot usando o próprio navegador, com os passos ao vivo. */
export interface BrowsePayload {
  action?: never
  bot_id?: string
  bot_name: string
  goal: string
  status: BrowseStatus
  step: string | null
  steps: string[]
}

/** Resposta de uma ferramenta embutida do modelo: imagens achadas ou o código que rodou. */
export interface BuiltinPayload {
  action?: never
  builtin_tool: 'web_search' | 'web_ler_pagina' | 'code_interpreter' | 'web_search_image' | 'image_search' | 'subagents'
  sources?: { title: string; url: string }[]
  // Etapa do loop de agente: o bot continuou e a resposta vem logo depois.
  step?: boolean
  found_images?: { title: string; url: string; page: string }[]
  code_runs?: { code: string; output: string }[]
}

/** Resposta dada no modo econômico (nível Rápido) porque um limite foi atingido. */
export interface EconPayload {
  action?: never
  econ: true
  reason: string | null
  suggestions?: string[]
}

/** Documentos editáveis da pessoa: instruções gerais, memória curada e orçamento de contexto. */
export interface AgentDocs {
  agents: string
  memory: string
  history_limit: number
  history_chars: number
}

/** Um fato que os bots guardaram na memória longa da pessoa. */
export interface BotMemory {
  id: string
  content: string
  saved_by: string
  status?: 'pending' | 'confirmed'
  created_at: string
}

/** Uma permissão salva pela pessoa: ferramenta que roda sem perguntar de novo. */
export interface ApprovalRule {
  id: string
  scope: 'conversation' | 'bot' | 'recipient'; recipient?: string | null
  server_label: string
  tool: string
  bot_name: string
  created_at: string
}

/** Resposta com próximos passos sugeridos pelo bot (botões embaixo da última mensagem). */
export interface ReplyPayload {
  action?: never
  suggestions?: string[]
  /** Passos feitos neste turno: [rótulo, deu certo] por etapa. */
  turn_steps?: [string, boolean][]
  web_search_message_id?: number
  web_search_used?: boolean
}

export type WatchSource = 'leads' | 'campaign' | 'inbox'

/** Card em que o bot propõe ficar de olho em algo; só roda depois do OK. */
/** Card da rotina do bot no chat: a proposta (stage proposal) ou uma execução (stage run). */
export interface RoutinePayload {
  action?: never
  stage: 'proposal' | 'run'
  status: 'proposed' | 'active' | 'cancelled' | 'queued' | 'running' | 'done' | 'partial' | 'error' | 'ask' | 'limit' | 'stopped'
  goal: string
  schedule: string
  interval_minutes?: number
  at?: string | null
  routine_id?: string
  step?: string | null
  // Resumo do que a execução entregou (o servidor guarda para comparar com a próxima).
  result?: string
  // Sem novidade desde a última execução: nenhuma mensagem nova, o resumo fica só no card.
  quiet?: boolean
}

export interface RoutineGoalInput {
  bot_id: string
  goal: string
  interval_minutes: number
  at?: string | null
}

export interface WatchInput {
  bot_id: string
  source: 'leads' | 'campaign' | 'inbox'
  what: string
  urgent_when: string
  interval_minutes: number
}

export interface WatchProposal {
  action?: never
  status: 'proposed' | 'active' | 'cancelled'
  source: WatchSource
  label: string
  what: string
  urgent_when: string
  interval_minutes: number
  watch_id?: string
}

export type AlertStatus = 'urgent' | 'resolved' | 'dismissed' | 'removed'

/** O vigia achou algo urgente: o que aconteceu, por que importa e o rascunho. */
export interface AlertPayload {
  action?: never
  status: AlertStatus
  event_id: number
  watch_id: string
  what: string
  source: WatchSource
  sender: string
  subject: string
  summary: string
  why: string
  draft: string
  received_at: string
  no_credits?: boolean
}

export interface Watch {
  id: string
  source: WatchSource
  what: string
  urgent_when: string
  interval_minutes: number
  active: boolean
  next_run_at: string
  last_run_at: string | null
  last_error: string | null
  hold_until: string | null
  held: boolean
  created_at: string
  has_key: boolean
  bot_id: string | null
  bot_name: string
  open_alerts: number
  events_today: number
  last_event_at: string | null
}

export interface WatchAlert {
  id: number
  watch_id: string
  sender: string
  subject: string
  summary: string
  why: string
  draft: string
  received_at: string
  message_id: number | null
  what: string
  bot_id: string | null
  bot_name: string
}

export interface ChatContextUsage {
  used: number
  limit: number
  chars_used: number
  chars_limit: number
  cleared_through: number
}

export interface ChatState {
  busy: boolean
  browsing?: boolean
  context?: ChatContextUsage
}

export interface SendOptions {
  editId?: number
  attachmentIds?: string[]
  plugins?: string[]
  agent?: boolean
  thinking?: boolean
  searchWeb?: boolean
  deepResearch?: boolean
  source?: 'voice'
}

/** Voz: o que o servidor libera. A chave da IA fica no servidor; o navegador só fala com a nossa API. */
export interface VoiceConfig {
  enabled: boolean
  reason: string | null
  max_seconds: number
  call_max_minutes: number
  sample_rate: number
  output_rate: number
  voices: { id: string; label: string }[]
  styles: { id: VoiceStyle; label: string }[]
}

export type VoiceStyle = 'natural' | 'profissional' | 'calma' | 'animada'
export interface VoicePrefs { voice: string; style: VoiceStyle }
export interface DelegationPayload {
  action: 'delegate'
  bot_id: string
  bot_name: string
  task: string
  status: 'review' | 'queued' | 'running' | 'done' | 'rejected' | 'error'
}

export interface McpTool {
  name: string
  title: string
  description: string
  read_only: boolean
}

export interface McpServer {
  id: string
  name: string
  url: string
  token_header: string
  has_token: boolean
  tools: McpTool[]
  synced_at: string | null
  last_error: string | null
  bot_ids: string[]
  /** Id no catálogo de ferramentas; vazio nos servidores adicionados à mão. */
  app?: string | null
}

export interface McpServerInput {
  name: string
  url: string
  token_header?: string
  token?: string
  clear_token?: boolean
}

export interface DesktopMachine {
  id: string
  name: string
  platform: string
  app_version: string
  last_seen_at: string
  created_at: string
  online: boolean
  web_session: boolean
}

export interface DesktopMachineCreated extends DesktopMachine {
  token: string
}

export interface InstallMcpPayload {
  action: 'install_mcp'
  name: string
  url: string
  token_header?: string
  why?: string
  bot_name?: string
  result?: string
  status: 'review' | 'done' | 'rejected' | 'error'
}

export interface MemoryProposalPayload {
  action: 'memory_proposal'
  memory_id: string
  fact: string; replaces?: string
  status: 'pending' | 'confirmed' | 'rejected'
}

/** Cartão generativo do bot: gráfico, tabela ou indicadores desenhados pelo front. */
export interface ShowCardPayload {
  action: 'show_card'
  card: {
    type: 'chart' | 'table' | 'kpis'
    title: string
    unit?: string
    labels?: string[]
    values?: number[]
    columns?: string[]
    rows?: string[][]
    items?: { label: string; value: string; delta?: string }[]
  }
}

interface AccessCardBase {
  bot_id: string
  bot_name: string
  // stopped/error: a tarefa retomada pelo cartão foi parada ou falhou depois de liberada.
  status: 'review' | 'approved' | 'rejected' | 'stopped' | 'error'
}

export interface AccessPayload extends AccessCardBase {
  action: 'access_request'
  service_name: string; service: string; token_help?: string | null
  why: string
}

export interface BrowsePermissionPayload extends AccessCardBase {
  action: 'browse_permission'
  need: 'permission' | 'confirm' | 'login'; form?: boolean | null; retry?: boolean | null; manual?: boolean; saved?: string | null; code?: string | null; expired?: boolean; held?: boolean
  goal: string
  site: string
  step: string | null; single?: boolean | null
  draft: string | null
  scope?: 'bot'
}

export interface McpCallPayload {
  action?: 'mcp_call' | 'google_call' | 'computer_call'
  server_id?: string
  server: string
  tool: string
  arguments: Record<string, unknown>
  why: string
  bot_name: string
  bot_id?: string
  read_only?: boolean
  /** Rodou sem cartão porque a pessoa já permitiu nesta conversa/neste agente. */
  allowed_by?: 'conversation' | 'bot' | 'recipient' | 'notify' | 'full'; recipient?: string
  /** Escopo escolhido ao aprovar este cartão. */
  scope?: 'conversation' | 'bot' | 'recipient'
  result?: string
  status: 'review' | 'queued' | 'running' | 'done' | 'rejected' | 'error'
}

export type DevAgent = 'opencode' | 'claude' | 'codex' | 'qwen' | 'demo'

export interface MachineConfig {
  repo: string
  base_branch: string
  agent: DevAgent
  agent_label: string
  /** Máquina padrão: a pasta de trabalho da empresa, sem nada salvo para o bot. */
  default?: boolean
  label?: string
  has_github_token: boolean
  has_agent_key: boolean
  uses_workspace_key: boolean
}

export interface MachineInfo {
  config: MachineConfig | null
  status: { available: boolean; exists: boolean; disk_mb: number; repos: string[]; busy: boolean }
  configured: boolean
  demo_agent: boolean
}

export interface MachineInput {
  repo: string
  base_branch: string
  agent: DevAgent
  github_token?: string
  agent_key?: string
  clear_agent_key?: boolean
}

export interface DevPayload {
  action?: undefined
  bot_id: string
  bot_name: string
  goal: string
  repo: string
  label?: string
  base: string
  branch: string
  agent: DevAgent
  status: 'queued' | 'running' | 'review' | 'pushing' | 'pushed' | 'push_error' | 'kept' | 'done' | 'error'
  step: string | null
  log?: string[]
  target?: string
  result?: { changed: boolean; commit: string; files: string[]; stat: string; summary: string; workflows: boolean; local?: boolean }
}

export type ApprovalStatus = 'pending' | 'approved' | 'rejected'
export type RoutineAction = 'check_campaign_failures' | 'check_missing_leads' | 'check_computer' | 'run_goal'

export interface ResultRow {
  lead_id: string
  name?: string
  email?: string
  campaign?: string
  error?: string
  source?: string
  in_crm?: boolean
}

export interface ResultPayload {
  action: RoutineAction
  title: string
  checked_at: string | null
  total: number | null
  routine: boolean
  rows: ResultRow[]
}

export interface ApprovalItem {
  lead_id: string
  lead_name: string
  email: string
  title: string
}

export interface ApprovalPayload {
  action: 'create_followup_tasks'
  items: ApprovalItem[]
}

export interface Routine {
  id: string
  action: RoutineAction
  /** Conferência do computador: app (whatsapp, gmail…) ou endereço https do site. */
  target: string
  /** Rotina do bot (run_goal): o que ele faz em cada execução. */
  goal: string
  /** Horário local "HH:MM" das rotinas diárias. */
  at: string | null
  interval_minutes: number
  next_run_at: string
  last_run_at: string | null
  last_error: string | null
  active: boolean
  bot_id: string | null
  bot_name: string | null
}

export interface Followup {
  id: string
  lead_id: string
  lead_name: string
  title: string
  created_at: string
  bot_name: string | null
}

export type BotFocus = 'messages' | 'schedule' | 'sales' | 'research' | 'analysis' | 'followup' | 'custom'
export type BotTone = 'direct' | 'friendly' | 'formal' | 'playful'
export type BotColor = 'pearl' | 'ember' | 'moss' | 'sky' | 'violet' | 'gold' | 'teal' | 'pink'
export type BotShape = 'round' | 'square' | 'flower' | 'star' | 'clover' | 'bean'

export type ModelTier = 'auto' | 'rapido' | 'equilibrado' | 'avancado'

export interface BotInput {
  name: string
  instructions: string
  focus: BotFocus
  tone: BotTone
  color: BotColor
  shape: BotShape
  model_tier?: ModelTier
  default_plugins?: string[]
  /** Skills específicas escolhidas; vazio/ausente combina automaticamente. */
  skills?: string[]
}

export interface SkillInfo {
  id: string
  description: string
  universal: boolean; group: 'atendimento' | 'trabalho'
}

export interface BotSuggestion {
  action: 'suggest_bot'
  name: string
  instructions: string
  focus: BotFocus
  reason: string
  skills?: string[]
  created_bot_id?: string
}

export interface TemplatePackage {
  version: 1
  description: string
  bot: BotInput
}

export interface TemplateListing {
  id: string
  template: TemplatePackage
  published_at: string
  mine: boolean
}

export interface TemplateCatalog {
  items: TemplateListing[]
  tools: { id: string; name: string }[]
  has_more: boolean
}

export interface BrowserApp {
  id: string
  name: string
  url: string
  connected: boolean
}

export interface BrowserStatus {
  has_profile?: boolean
  available: boolean
  running: boolean
  apps: BrowserApp[]
}

export interface UsageModel {
  provider: string
  model: string
  calls: number
  errors: number
  rate_limited: number
  tokens_in: number
  tokens_out: number
  avg_latency_ms: number
  last_at: string
}

export interface UsageLimit {
  provider: string
  model: string
  seen_at: string
  limits: Partial<Record<'requests_limit' | 'requests_remaining' | 'tokens_limit' | 'tokens_remaining' | 'reset', number | string>>
}

export interface Usage {
  scope: 'company' | 'user'
  today: { calls: number; tokens: number }
  week: { calls: number; tokens: number; errors: number; rate_limited: number }
  models: UsageModel[]
  daily: { day: string; calls: number; tokens: number }[]
  limits: UsageLimit[]
  browser: { available: boolean; sessions: number; max: number }
}

export interface CreditWindow { used: number; limit: number }

export interface CreditPack {
  id: string; pix?: import('./billingApi').Pix | null
  sku: string
  label: string
  credits: number
  used: number
  price_cents: number
  created_at: string
  paid_at: string | null; state: 'paid' | 'pending' | 'cancelled' | 'expired'
  expires_at: string | null
}

export interface CreditSettings {
  daily_pct: number
  weekly_pct: number
  person_factor: number
  agent_task_cap: number
  econ_daily_credits: number
  agent_tasks_daily: number; auto_advanced_pct: number
}

/** normal: franquia; pack: excedente pré-pago; econ: modo econômico; byok: chave própria. */
export type CreditMode = 'normal' | 'pack' | 'econ' | 'blocked' | 'byok'

export interface CreditStatus {
  mode: CreditMode
  reason: string | null
  warning: 80 | 100 | null
  month: CreditWindow
  week: CreditWindow
  day: CreditWindow
  person_day: CreditWindow
  econ_day: CreditWindow
  agent_tasks: CreditWindow; auto_advanced: CreditWindow // o que o Automático gastou no Avançado
  agent_task_cap: number; plan?: string; own_key?: boolean
  packs_left: number
  packs: CreditPack[]
  catalog: { sku: string; credits: number; price_cents: number; label: string; link: string }[]
  tiers: { id: ModelTier; label: string; per_reply: number }[]
  settings: CreditSettings & { monthly_credits: number }
  users: number
  admin: boolean
  demo: boolean; pix?: boolean
}

export interface ReplyDraft {
  summary: string
  draft: string
  econ: boolean
  locked_send: boolean
}

export interface PlatformCompany {
  id: string; plan_status: PlanStatus; trial_ends_at: string | null
  name: string
  is_demo: boolean
  created_at: string
  suspended_at: string | null
  monthly_credits: number
  allow_external_ai: boolean
  plan?: string; own_key?: boolean
  users: number
  bots: number
  credits_used: number
  packs_left: number
  last_activity: string | null
}

export interface PlatformOverview {
  totals: {
    companies: number
    suspended: number
    users: number
    bots: number
    credits_month: number
    packs_revenue_cents: number
    packs_pending: number
    signups_pending: number
  }
  companies: PlatformCompany[]
}

export interface PlatformUser {
  id: string
  name: string
  email: string
  role: WorkspaceRole
  platform_admin: boolean
  disabled_at: string | null
  company_id: string
  company: string
  suspended_at: string | null
  is_demo: boolean
  session_until: string | null
  created_at: string
  last_seen_at: string | null
}

export const signupSources = {
  instagram: 'Instagram',
  linkedin: 'LinkedIn',
  tiktok: 'TikTok',
  youtube: 'YouTube',
  google: 'Google',
  indicacao: 'Indicação de alguém',
  evento: 'Evento',
  outro: 'Outro',
} as const
export type SignupSource = keyof typeof signupSources
export type SignupStatus = 'pending' | 'approved' | 'rejected'

export interface AccessRequest {
  email: string
  name: string
  phone: string
  company: string
  source: SignupSource
  source_detail: string
}

export interface PlatformSignup {
  id: string
  email: string
  name: string
  phone: string | null
  company: string | null
  source: SignupSource
  source_detail: string | null
  status: SignupStatus
  created_at: string
  decided_at: string | null
  company_id: string | null
  decided_by: string | null
}

export interface ApprovedSignup {
  email: string
  name: string
  company: string
  company_id: string
  link: string
  expires_at: string
  emailed: boolean
}

export interface PlatformEvent {
  id: number
  action: string
  subject: string
  created_at: string
  actor: string
  company_id?: string | null
  company: string | null
  initiator_kind?: string
  initiator_id?: string | null
}

export interface DayPoint {
  day: string
  companies: number
  users: number
  messages: number
  people: number
  credits: number
}

export interface PlatformCosts {
  token_plan: {
    calls_30d: number
    tokens_in_30d: number
    tokens_out_30d: number
    estimated_usd_30d: number
    models: { model: string; calls: number; tokens_in: number; tokens_out: number; estimated_usd: number }[]
  }
  sendgrid: {
    provider: string | null
    issue: string | null
    status: 'ok' | 'unavailable' | 'not_configured'
    requests_30d: number | null
    delivered_30d: number | null
  }
  opencode_go: {
    status: 'ok' | 'no_go' | 'unavailable' | 'not_configured'
    usage: Record<string, { status: string; percent: number; resetsAt?: string }> | null
  }
}

export interface PlatformMetrics {
  cost: { limit_usd: number; items: { company_id: string; name: string; day: string; usd: number }[] }; reserve: { configured: boolean; answered: number; failed: number }; mail?: { provider: string | null; issue: string | null }
  primary_ai: { provider: string; model: string | null; host: string | null }
  own_credits: { mode: CreditMode; month: CreditWindow; packs_left: number }
  kpis: {
    companies: number
    companies_new: number
    users: number
    users_new: number
    dau: number
    wau: number
    mau: number
    messages: number
    bots: number
    bots_new: number
    signups_pending: number
    signups_new: number
    revenue_cents: number
    credits_30d: number
    ai: { calls: number; errors: number; tokens: number; latency_ms: number }
  }
  series: DayPoint[]
  top_companies: { id: string; name: string; suspended_at: string | null; credits: number; calls: number; people: number; messages: number }[]
  models: { provider: string; model: string; calls: number; errors: number; tokens_in: number; tokens_out: number; latency_ms: number }[]
  sources: { source: SignupSource; total: number; approved: number }[]
  health: {
    jobs: { queued: number; running: number; oldest_queued_seconds: number | null }
    routines: { active: number; failing: number; late: number }
  }
  services: {
    browser: { available: boolean; sessions: number; max: number }
    workstation: { configured: boolean }
  }
}

export interface PlatformMember {
  id: string
  name: string
  email: string
  role: WorkspaceRole
  platform_admin: boolean
  disabled_at: string | null
  created_at: string
  last_seen_at: string | null
  online: boolean
}

export interface PlatformCompanyDetail {
  id: string; plan_status: PlanStatus; trial_ends_at: string | null; payment_link: string
  name: string
  notes: string
  is_demo: boolean
  created_at: string
  suspended_at: string | null
  monthly_credits: number
  allow_external_ai: boolean
  plan: string; own_key: boolean; custom_plan: import('./billingApi').CustomTerms | null; plan_offer: import('./billingApi').CustomTerms | null
  extra_bots: number
  extra_seats: number
  extra_machines: number
  plan_limits: PlanLimits
  plan_usage: { bots: number; users: number; machines_running: number }
  members: PlatformMember[]
  bots: { id: string; name: string; focus: string; model_tier: string; created_at: string; owner: string; last_used: string | null }[]
  invites: { id: string; email: string; role: WorkspaceRole; created_at: string; expires_at: string }[]
  usage: { month: string; credits: number; calls: number }[]
  packs: { id: string; sku: string; credits: number; used: number; price_cents: number; created_at: string; cancelled_at: string | null; paid_at: string | null; expires_at: string | null; note: string | null }[]
  consumption: {
    bots: ConsumptionRow[]
    people: ConsumptionRow[]
    tiers: ConsumptionRow[]
    ai: { calls: number; errors: number; tokens: number; latency_ms: number }
  }
  history: { origin: 'platform' | 'workspace'; action: string; subject: string; created_at: string; actor: string | null }[]
}

export interface ConsumptionRow { label: string; credits: number; uses: number }

export interface PlatformErrors {
  summary: { ai_errors: number; ai_calls: number; app_errors: number; routines_failing: number }
  groups: { company_id: string; company: string; provider: string; model: string; status: number; total: number; last_at: string }[]
  ai: { id: number; company_id: string; company: string; person: string | null; bot: string | null; provider: string; model: string; status: number; latency_ms: number; created_at: string }[]
  app: { id: number; source: 'api' | 'worker'; company_id: string | null; company: string | null; person: string | null; method: string | null; path: string | null; error: string; detail: string | null; created_at: string }[]
  routines: { id: string; company_id: string; company: string; bot: string | null; action: string; target: string; last_run_at: string | null; last_error: string }[]
}

export interface Announcement {
  id: string
  message: string
  level: 'info' | 'warning'
}

export interface PlatformAnnouncement extends Announcement {
  company_id: string | null
  company: string | null
  starts_at: string
  ends_at: string | null
  created_at: string
  created_by: string | null
  live: boolean
}

export type AutonomyLevel = 'ask' | 'notify' | 'full'
export interface Bot extends BotInput {
  id: string
  autonomy: AutonomyLevel
  computer_enabled: boolean; whatsapp?: boolean
  pinned?: boolean
  last_message?: string | null
  last_at?: string | null
  working?: boolean
  needs_you?: boolean
  unread?: number
  alarmed?: boolean
  watching?: boolean
}

export interface Task {
  id: string
  status: 'pending' | 'completed' | 'cancelled' | 'failed'
  error: string | null
  run_at: string
  finished_at: string | null
  missing_count: number | null
}

export interface Notice {
  id: string
  content: string
  created_at: string
  read_at: string | null
}

export type IntegrationProvider = 'server' | 'mock' | 'openai' | 'gemini' | 'anthropic' | 'xai' | 'ollama' | 'lmstudio'

export interface IntegrationStatus {
  provider: IntegrationProvider
  model: string
  model_fast: string
  model_advanced: string
  has_key: boolean
  local_endpoint: string
}

export type GoogleProduct = 'gmail' | 'agenda' | 'drive' | 'docs' | 'sheets' | 'slides' | 'tasks'

export interface GooglePluginStatus {
  configured: boolean
  connected: boolean
  drive_enabled: boolean
  write_enabled: boolean
  tasks_enabled: boolean
  /** Permissão concedida por serviço (login individual de cada plugin). */
  products: Record<GoogleProduct, boolean>
  email: string | null
  bot_ids: string[]
  bot_products: Record<string, GoogleProduct[]>
}

export interface IntegrationInput {
  provider: IntegrationProvider
  model?: string
  model_fast?: string
  model_advanced?: string
  local_endpoint?: string
  clear_api_key?: boolean
  api_key?: string
}

export class ApiError extends Error {
  constructor(public status: number, message: string, public data?: { companies?: LoginCompanyChoice[] }) {
    super(message)
  }
}

export interface LoginCompanyChoice {
  company_id: string
  name: string
  role: string | null
}

export interface MyCompany {
  company_id: string
  name: string
  role: string | null
  user_id: string | null
  suspended: boolean
  via_platform: boolean
}

export async function request<T>(
  route: string,
  options: { method?: 'POST' | 'PUT' | 'DELETE'; body?: object; signal?: AbortSignal } = {},
): Promise<T> {
  const headers = new Headers({ Accept: 'application/json' })
  headers.set('X-Dot-Request', '1')
  if (openSpace.id !== null) headers.set('X-Dot-Space', openSpace.id)
  if (options.body) headers.set('Content-Type', 'application/json')
  const response = await fetch('/api' + route, {
    method: options.method,
    body: JSON.stringify(options.body),
    headers,
    signal: options.signal,
  })
  if (!response.ok) {
    const error: { detail?: unknown } = await response.json().catch(() => ({}))
    throw new ApiError(
      response.status,
      typeof error.detail === 'string' ? error.detail : 'A solicitação falhou. Tente de novo.',
      typeof error.detail === 'object' && error.detail !== null
        ? error.detail as { companies?: LoginCompanyChoice[] } : undefined,
    )
  }
  if (response.status === 204 || response.status === 202) return undefined as T
  const text = await response.text()
  return (text ? JSON.parse(text) : undefined) as T
}

export interface PlatformSettingsView {
  agent: { agent: string; configured: string | null; environment: string | null }
  models: {
    models: Record<string, { value: string | null; configured: string | null; environment: string | null }>
    coding: { provider: string; configured_provider: string | null; model: string | null; configured_model: string | null; environment_model: string | null }
  }
  features: Record<string, { value: boolean; configured: boolean | null; environment: boolean | null }>
  mail: {
    provider: string | null; issue: string | null; configured_provider: string | null
    mail_from: string | null; configured_from: string | null
    public_url: string | null; configured_public_url: string | null
  }
  limits: {
    voice_max_seconds: { value: number; configured: number | null; environment: number | null }
    voice_call_max_minutes: { value: number; configured: number | null; environment: number | null }
    workstation_job_timeout: { value: number; configured: number | null; environment: number | null }
    llm_timeout: { value: number; configured: number | null; environment: number | null }
    credit_unit_usd: { value: number; configured: string | null; environment: string | null }; daily_cost_alert_usd: { value: number; configured: string | null }
  }
}

export interface PlatformSettingsInput {
  signup_requests: boolean | null; registration: boolean | null
  voice_enabled: boolean | null; workstation_enabled: boolean | null
  email_provider: 'auto' | 'sendgrid' | 'smtp' | 'off' | null
  mail_from: string | null; public_url: string | null
  voice_max_seconds: number | null; voice_call_max_minutes: number | null
  workstation_job_timeout: number | null; llm_timeout: number | null; credit_unit_usd: number | null; daily_cost_alert_usd: number | null
}

export const api = {
  me: (signal?: AbortSignal) => request<User>('/me', { signal }).then(rememberSpace),
  publicConfig: (signal: AbortSignal) => request<{ demo: boolean; registration: boolean; local_registration: boolean; signup_requests?: boolean }>('/auth/config', { signal }),
  requestAccess: (payload: AccessRequest) => request<void>('/auth/registration/access', { method: 'POST', body: payload }),
  requestPasswordReset: (email: string) =>
    request<void>('/auth/password/reset/request', { method: 'POST', body: { email } }),
  acceptPasswordReset: (token: string, password: string) =>
    request<void>('/auth/password/reset/accept', { method: 'POST', body: { token, password } }),
  requestRegistration: (email: string) =>
    request<void>('/auth/registration/request', { method: 'POST', body: { email } }),
  registerLocally: (email: string, company: string, name: string, password: string) =>
    request<User>('/auth/registration/local', { method: 'POST', body: { email, company, name, password } }),
  acceptRegistration: (token: string, company: string, name: string, password: string) =>
    request<User>('/auth/registration/accept', { method: 'POST', body: { token, company, name, password } }),
  previewInvite: (token: string, signal: AbortSignal) =>
    request<InviteDetails>('/auth/invitations/preview', { method: 'POST', body: { token }, signal }),
  acceptInvite: (token: string, name: string, password: string) =>
    request<User>('/auth/invitations/accept', { method: 'POST', body: { token, name, password } }),
  workspace: (signal?: AbortSignal) => request<WorkspaceInfo>('/workspace', { signal }),
  issueInvite: (email: string, role: WorkspaceRole) =>
    request<{ token: string; expires_at: string; emailed: boolean }>('/workspace/invitations', { method: 'POST', body: { email, role } }),
  revokeInvite: (id: string) => request<void>(`/workspace/invitations/${id}/revoke`, { method: 'POST' }),
  memberAccess: (id: string, enabled: boolean) =>
    request<void>(`/workspace/members/${id}/access`, { method: 'POST', body: { enabled } }),
  memberTemporaryPassword: (id: string) =>
    request<{ password: string; expires_in_hours: number }>(`/workspace/members/${id}/temporary-password`, { method: 'POST' }),
  memories: (signal?: AbortSignal) => request<BotMemory[]>('/memories', { signal }),
  skills: (signal?: AbortSignal) => request<{ skills: SkillInfo[] }>('/skills', { signal }),
  library: (params: { q?: string; kind?: string; limit?: number; offset?: number }, signal?: AbortSignal) =>
    request<{ items: Attachment[]; total: number; limit: number; offset: number }>(
      `/attachments/library?q=${encodeURIComponent(params.q ?? '')}&kind=${encodeURIComponent(params.kind ?? '')}`
      + `&limit=${params.limit ?? 60}&offset=${params.offset ?? 0}`, { signal }),
  agentDocs: (signal?: AbortSignal) => request<AgentDocs>('/me/agent-docs', { signal }),
  updateAgentDocs: (body: Partial<AgentDocs>) => request<AgentDocs>('/me/agent-docs', { method: 'PUT', body }),
  forgetMemory: (id: string) => request<void>(`/memories/${id}`, { method: 'DELETE' }),
  forgetAllMemories: () => request<void>('/memories', { method: 'DELETE' }),
  updateProfile: (name: string) => request<User>('/me/profile', { method: 'POST', body: { name } }),
  changePassword: (current: string, next: string) =>
    request<void>('/me/password', { method: 'POST', body: { current_password: current, new_password: next } }),
  aiPolicy: (allowed: boolean) =>
    request<void>('/workspace/ai-policy', { method: 'POST', body: { allow_external_ai: allowed } }),
  login: (email: string, password: string, companyId?: string) =>
    request<User>('/login', {
      method: 'POST',
      body: { email, password, ...(companyId ? { company_id: companyId } : {}) },
    }),
  myCompanies: (signal?: AbortSignal) =>
    request<{ companies: MyCompany[]; platform_admin: boolean }>('/me/companies', { signal }),
  switchCompany: (companyId: string) =>
    request<User>('/me/switch-company', { method: 'POST', body: { company_id: companyId } }),
  logout: (endpoint?: string) => request<void>('/logout', { method: 'POST', body: { endpoint } }),
  pushStatus: (endpoint?: string, signal?: AbortSignal) =>
    request<{ public_key: string | null; active: boolean }>('/push/status', { method: 'POST', body: { endpoint }, signal }),
  subscribePush: (endpoint: string, keys: { p256dh: string; auth: string }) =>
    request<void>('/push/subscribe', { method: 'POST', body: { endpoint, keys } }),
  unsubscribePush: (endpoint: string) =>
    request<void>('/push/unsubscribe', { method: 'POST', body: { endpoint } }),
  chat: (botId: string | undefined, before?: number, signal?: AbortSignal) => {
    const query = new URLSearchParams()
    if (botId) query.set('bot_id', botId)
    if (before !== undefined) query.set('before', String(before))
    return request<Message[]>(`/chat?${query}`, { signal })
  },
  chatState: (botId?: string, signal?: AbortSignal) =>
    request<ChatState>(botId ? `/chat/state?bot_id=${encodeURIComponent(botId)}` : '/chat/state', { signal }),
  clearChat: (botId?: string) => request<ChatContextUsage>('/chat/clear', { method: 'POST', body: { bot_id: botId } }),
  compactChat: (botId?: string) => request<{ compacted: boolean; messages?: number; context: ChatContextUsage }>(
    '/chat/compact', { method: 'POST', body: { bot_id: botId } }),
  stopChat: (botId?: string) => request<void>('/chat/stop', { method: 'POST', body: { bot_id: botId } }),
  useWebSearchOffer: (offerId: number, botId?: string) => request<void>('/chat', {
    method: 'POST', body: { content: '', bot_id: botId, web_search_offer: offerId },
  }),
  send: (content: string, botId?: string, options: SendOptions = {}) =>
    request<void>('/chat', {
      method: 'POST',
      body: {
        content,
        bot_id: botId,
        attachment_ids: options.attachmentIds ?? [],
        plugins: options.plugins ?? [],
        agent: options.agent ?? false,
        ...(options.thinking ? { thinking: true } : {}),
        ...(options.searchWeb ? { search_web: true } : {}),
        ...(options.deepResearch ? { deep_research: true } : {}),
        edit_id: options.editId,
        ...(options.source ? { source: options.source } : {}),
      },
    }),
  voiceConfig: (signal?: AbortSignal) => request<VoiceConfig>('/voice', { signal }),
  voicePrefs: (botId?: string, signal?: AbortSignal) =>
    request<VoicePrefs>(`/voice/prefs${botId ? `?bot_id=${encodeURIComponent(botId)}` : ''}`, { signal }),
  saveVoicePrefs: (botId: string | undefined, prefs: VoicePrefs) =>
    request<VoicePrefs>('/voice/prefs', { method: 'POST', body: { bot_id: botId, ...prefs } }),
  voicePreview: async (prefs: VoicePrefs) => {
    const response = await fetch('/api/voice/preview', {
      method: 'POST',
      body: JSON.stringify(prefs),
      headers: { 'X-Dot-Request': '1', 'Content-Type': 'application/json' },
    })
    if (!response.ok) {
      const error: { detail?: unknown } = await response.json().catch(() => ({}))
      throw new ApiError(response.status, typeof error.detail === 'string' ? error.detail : 'Não consegui tocar a amostra.')
    }
    return response.arrayBuffer()
  },
  transcribe: async (pcm: Int16Array<ArrayBuffer>, botId?: string, signal?: AbortSignal) => {
    const query = botId ? `?bot_id=${encodeURIComponent(botId)}` : ''
    const response = await fetch('/api/voice/transcribe' + query, {
      method: 'POST',
      body: pcm,
      headers: { 'X-Dot-Request': '1', 'Content-Type': 'audio/pcm', Accept: 'application/json' },
      signal,
    })
    if (!response.ok) {
      const error: { detail?: unknown } = await response.json().catch(() => ({}))
      throw new ApiError(response.status, typeof error.detail === 'string' ? error.detail : 'Não consegui transcrever o áudio. Tente de novo.')
    }
    return response.json() as Promise<{ text: string; seconds: number }>
  },
  proposeDelegation: (botId: string | undefined, targetId: string, task: string) =>
    request<{ id: number }>('/chat/delegate', {
      method: 'POST', body: { bot_id: botId, target_id: targetId, task },
    }),
  upload: async (file: File) => {
    const response = await fetch('/api/attachments', {
      method: 'POST',
      body: file,
      headers: {
        'X-Dot-Request': '1',
        'Content-Type': file.type || 'application/octet-stream',
        'X-File-Name': encodeURIComponent(file.name),
      },
    })
    if (!response.ok) {
      const error: { detail?: unknown } = await response.json().catch(() => ({}))
      throw new ApiError(response.status, typeof error.detail === 'string' ? error.detail : 'Não consegui enviar o arquivo.')
    }
    return response.json() as Promise<Attachment>
  },
  agent: (botId: string, command: 'pause' | 'resume' | 'stop') =>
    request<{ active: boolean; paused: boolean }>(`/bots/${botId}/browser/agent`, { method: 'POST', body: { command } }),
  bots: (signal?: AbortSignal) => request<Bot[]>('/bots', { signal }),
  deleteBot: (id: string) => request<void>(`/bots/${id}/delete`, { method: 'POST' }),
  pinBot: (id: string, pinned: boolean) =>
    request<{ id: string; pinned: boolean }>(`/bots/${id}/pin`, { method: 'POST', body: { pinned } }),
  integration: (signal?: AbortSignal) => request<IntegrationStatus>('/integrations', { signal }),
  briefing: (signal?: AbortSignal) => request<{ enabled: boolean }>('/me/briefing', { signal }),
  setBriefing: (enabled: boolean) =>
    request<{ enabled: boolean }>('/me/briefing', { method: 'PUT', body: { enabled } }),
  googlePlugin: (signal?: AbortSignal) => request<GooglePluginStatus>('/plugins/google', { signal }),
  connectGoogle: (product?: GoogleProduct, approvalId?: string) =>
    request<{ url: string }>('/plugins/google/connect', { method: 'POST', body: { product, approval_id: approvalId } }),
  disconnectGoogle: () => request<void>('/plugins/google', { method: 'DELETE' }),
  googleBotAccess: (id: string, enabled: boolean, product?: GoogleProduct) =>
    request<void>(`/plugins/google/bots/${id}`, { method: 'POST', body: product ? { enabled, product } : { enabled } }),
  moveConversation: (fromBotId: string, toBotId: string) =>
    request<{ conversation_id: string; messages: number }>('/conversations/move', { method: 'POST', body: { from_bot_id: fromBotId, to_bot_id: toBotId } }),
  saveIntegration: (input: IntegrationInput) =>
    request<IntegrationStatus>('/integrations', { method: 'POST', body: input }),
  testIntegration: (input: IntegrationInput) =>
    request<void>('/integrations/test', { method: 'POST', body: input }),
  integrationModels: (input: IntegrationInput) =>
    request<string[]>('/integrations/models', { method: 'POST', body: input }),
  templateCatalog: (query: string, mine: boolean, page: number, signal?: AbortSignal) =>
    request<TemplateCatalog>('/templates?' + new URLSearchParams({ q: query, mine: String(mine), page: String(page) }), { signal }),
  previewTemplate: (template: object) =>
    request<TemplatePackage>('/templates/preview', { method: 'POST', body: template }),
  publishTemplate: (botId: string, template: TemplatePackage) =>
    request<TemplateListing>('/templates', { method: 'POST', body: { bot_id: botId, template } }),
  importTemplate: (name: string, template: TemplatePackage) =>
    request<Bot>('/templates/import', { method: 'POST', body: { name, template } }),
  installTemplate: (id: string, name: string) =>
    request<Bot>(`/templates/${id}/install`, { method: 'POST', body: { name } }),
  unpublishTemplate: (id: string) =>
    request<void>(`/templates/${id}/unpublish`, { method: 'POST' }),
  guideTier: () => request<{ tier: ModelTier }>('/guide/tier'),
  setGuideTier: (tier: ModelTier) => request<{ tier: ModelTier }>('/guide/tier', { method: 'POST', body: { tier } }),
  setBotTier: (id: string, tier: ModelTier) => request<Bot>(`/bots/${id}/tier`, { method: 'POST', body: { tier } }),
  setBotAutonomy: (id: string, level: AutonomyLevel) =>
    request<Bot>(`/bots/${id}/autonomy`, { method: 'POST', body: { level } }),
  setBotComputerAccess: (id: string, enabled: boolean) =>
    request<Bot>(`/bots/${id}/computer-access`, { method: 'POST', body: { enabled } }),
  botSystems: (botId: string, signal?: AbortSignal) =>
    request<Array<{ id: string; name: string; url: string; last_login_at: string | null; created_at: string }>>(
      `/bots/${botId}/systems`, { signal }),
  createBotSystem: (botId: string, body: { name: string; url: string }) =>
    request<{ id: string; name: string; url: string; last_login_at: string | null; created_at: string }>(
      `/bots/${botId}/systems`, { method: 'POST', body }),
  deleteBotSystem: (botId: string, systemId: string) =>
    request<void>(`/bots/${botId}/systems/${systemId}`, { method: 'DELETE' }),
  openBotSystem: (botId: string, systemId: string) =>
    request<{ ok: boolean; opened_url: string | null; last_login_at: string | null }>(
      `/bots/${botId}/systems/${systemId}/open`, { method: 'POST', body: {} }),
  desktopActivity: (signal?: AbortSignal) =>
    request<Array<{ id: number; tool: string; target: string; result_summary: string; bot_name: string | null; created_at: string }>>(
      '/desktop/activity', { signal }),
  saveBot: (input: BotInput, id?: string) =>
    request<Bot>(id ? `/bots/${id}` : '/bots?greet=true', { method: 'POST', body: input }),
  installBotSkill: (botId: string, skillId: string) =>
    request<Bot>(`/bots/${botId}/skills`, { method: 'POST', body: { skill_id: skillId } }),
  createSuggestedBot: (messageId: number, input: BotInput) =>
    request<Bot>(`/bot-suggestions/${messageId}/create`, { method: 'POST', body: input }),
  browser: (id: string, signal?: AbortSignal) => request<BrowserStatus>(`/bots/${id}/browser`, { signal }),
  resetBrowser: (id: string) => request<void>(`/bots/${id}/browser/reset`, { method: 'POST' }),
  markRead: (botId?: string) => request<void>('/chat/read', { method: 'POST', body: { bot_id: botId } }),
  decide: (id: string, decision: 'approve' | 'reject', option?: 'base' | 'branch', scope?: 'once' | 'conversation' | 'bot' | 'recipient', token?: string) =>
    request<{ id: string; status: ApprovalStatus; connect?: GoogleProduct | `app:${string}` }>(`/approvals/${id}/decide`, { method: 'POST', body: { decision, option: option ?? 'base', scope: scope ?? 'once', ...(token ? { token } : {}) } }),
  approvalRules: (signal?: AbortSignal) => request<ApprovalRule[]>('/approval-rules', { signal }),
  deleteApprovalRule: (id: string) => request<void>(`/approval-rules/${id}`, { method: 'DELETE' }),
  reviewMemory: (memoryId: string, approve: boolean) =>
    request<{ status: 'confirmed' | 'rejected' }>('/chat/memory-review', { method: 'POST', body: { memory_id: memoryId, approve } }),
  machine: (botId: string, signal?: AbortSignal) => request<MachineInfo>(`/bots/${botId}/machine`, { signal }),
  saveMachine: (botId: string, input: MachineInput) => request<MachineConfig>(`/bots/${botId}/machine`, { method: 'POST', body: input }),
  deleteMachine: (botId: string) => request<void>(`/bots/${botId}/machine`, { method: 'DELETE' }),
  followups: (signal?: AbortSignal) => request<Followup[]>('/followups', { signal }),
  routines: (signal?: AbortSignal, botId?: string) =>
    request<Routine[]>(botId ? `/routines?bot_id=${encodeURIComponent(botId)}` : '/routines', { signal }),
  usage: (signal?: AbortSignal) => request<Usage>('/usage', { signal }),
  credits: (signal?: AbortSignal) => request<CreditStatus>('/credits', { signal }),
  platformOverview: (signal?: AbortSignal) => request<PlatformOverview>('/platform/overview', { signal }),
  platformUsers: (query: string, signal?: AbortSignal) =>
    request<PlatformUser[]>(`/platform/users?q=${encodeURIComponent(query)}`, { signal }),
  platformAudit: (filter: { q?: string; action?: string; company?: string; initiator?: string }, signal?: AbortSignal) =>
    request<PlatformEvent[]>(`/platform/audit?${new URLSearchParams(Object.entries(filter).filter(([, value]) => value) as [string, string][])}`, { signal }),
  platformErrors: (days: number, company: string, signal?: AbortSignal) =>
    request<PlatformErrors>(`/platform/errors?days=${days}${company ? `&company=${company}` : ''}`, { signal }),
  platformMetrics: (signal?: AbortSignal) => request<PlatformMetrics>('/platform/metrics', { signal }),
  platformCosts: (signal?: AbortSignal) => request<PlatformCosts>('/platform/costs', { signal }),
  platformCompanyDetail: (id: string, signal?: AbortSignal) => request<PlatformCompanyDetail>(`/platform/companies/${id}`, { signal }),
  platformCreateCompany: (name: string, email: string) =>
    request<ApprovedSignup>('/platform/companies', { method: 'POST', body: { name, email } }),
  platformInvite: (id: string, email: string, role: WorkspaceRole) =>
    request<ApprovedSignup>(`/platform/companies/${id}/invite`, { method: 'POST', body: { email, role } }),
  platformEndCompanySessions: (id: string) => request<{ ended: number }>(`/platform/companies/${id}/sessions/end`, { method: 'POST' }),
  platformEndUserSessions: (id: string) => request<{ ended: number }>(`/platform/users/${id}/sessions/end`, { method: 'POST' }),
  platformImpersonate: (id: string) => request<{ ok: boolean }>(`/platform/users/${id}/impersonate`, { method: 'POST' }),
  platformDefaultAgent: (signal?: AbortSignal) =>
    request<{ agent: 'opencode' | 'qwen'; configured: 'opencode' | 'qwen' | null; environment: 'opencode' | 'qwen' | null }>(
      '/platform/settings/default-agent', { signal }),
  updatePlatformDefaultAgent: (agent: 'opencode' | 'qwen' | null) =>
    request<{ agent: 'opencode' | 'qwen'; configured: 'opencode' | 'qwen' | null; environment: 'opencode' | 'qwen' | null }>(
      '/platform/settings/default-agent', { method: 'PUT', body: { agent } }),
  platformModels: (signal?: AbortSignal) => request<{
    models: Record<'chat_rapido' | 'chat_equilibrado' | 'chat_avancado' | 'voice_model' | 'image_model' | 'video_model',
      { value: string | null; configured: string | null; environment: string | null }>
    coding: { provider: string; configured_provider: string | null; model: string | null; configured_model: string | null; environment_model: string | null }
    chat: { provider: string; configured_provider: string | null }
  }>('/platform/settings/models', { signal }),
  updatePlatformModels: (body: {
    chat_rapido: string | null; chat_equilibrado: string | null; chat_avancado: string | null
    voice_model: string | null; image_model: string | null; video_model: string | null
    chat_provider: 'server' | 'opencode'; coding_provider: 'server' | 'opencode'; coding_model: string | null
  }) => request<{
    models: Record<'chat_rapido' | 'chat_equilibrado' | 'chat_avancado' | 'voice_model' | 'image_model' | 'video_model',
      { value: string | null; configured: string | null; environment: string | null }>
    coding: { provider: string; configured_provider: string | null; model: string | null; configured_model: string | null; environment_model: string | null }
    chat: { provider: string; configured_provider: string | null }
  }>('/platform/settings/models', { method: 'PUT', body }),
  platformModelCatalog: (signal?: AbortSignal) => request<{
    models: { id: string; source: string; categories: string[] }[]
    sources: Record<string, string>; cached: boolean
  }>('/platform/settings/model-catalog', { signal }),
  platformSettings: (signal?: AbortSignal) => request<PlatformSettingsView>('/platform/settings', { signal }),
  updatePlatformSettings: (body: PlatformSettingsInput) =>
    request<PlatformSettingsView>('/platform/settings', { method: 'PUT', body }),
  endImpersonation: () => request<void>('/impersonation/end', { method: 'POST' }),
  platformCompanyAccess: (id: string) => request<{ ok: boolean }>(`/platform/companies/${id}/access`, { method: 'POST' }),
  endCompanyAccess: () => request<void>('/company-access/end', { method: 'POST' }),
  announcements: (signal?: AbortSignal) => request<Announcement[]>('/announcements', { signal }),
  platformAnnouncements: (signal?: AbortSignal) => request<PlatformAnnouncement[]>('/platform/announcements', { signal }),
  platformCreateAnnouncement: (body: { message: string; level: 'info' | 'warning'; company_id: string | null; days: number }) =>
    request<void>('/platform/announcements', { method: 'POST', body }),
  platformEndAnnouncement: (id: string) => request<void>(`/platform/announcements/${id}/end`, { method: 'POST' }),
  platformCompany: (id: string, change: {
    monthly_credits?: number; suspended?: boolean; name?: string; notes?: string
    plan?: string; extra_bots?: number; extra_seats?: number; extra_machines?: number
  }) =>
    request<void>(`/platform/companies/${id}`, { method: 'POST', body: change }),
  deleteCompany: (id: string) =>
    request<void>(`/platform/companies/${id}`, { method: 'DELETE' }),
  platformGrant: (id: string, credits: number, note: string) =>
    request<{ id: string }>(`/platform/companies/${id}/grant`, { method: 'POST', body: { credits, note } }),
  platformSignups: (status: SignupStatus, signal?: AbortSignal) =>
    request<PlatformSignup[]>(`/platform/signups?status=${status}`, { signal }),
  platformApproveSignup: (id: string, company: string) =>
    request<ApprovedSignup>(`/platform/signups/${id}/approve`, { method: 'POST', body: { company } }),
  platformRejectSignup: (id: string) => request<void>(`/platform/signups/${id}/reject`, { method: 'POST' }),
  platformUser: (id: string, change: { enabled?: boolean; role?: WorkspaceRole; platform_admin?: boolean }) =>
    request<void>(`/platform/users/${id}`, { method: 'POST', body: change }),
  buyPack: (sku: string) =>
    request<CreditPack & { pending: boolean }>('/credits/packs', { method: 'POST', body: { sku } }),
  saveCreditSettings: (settings: CreditSettings) =>
    request<void>('/credits/settings', { method: 'POST', body: settings }),
  suggestReply: (botId: string, note: string) =>
    request<ReplyDraft>(`/bots/${botId}/browser/suggest`, { method: 'POST', body: { note } }),
  createRoutine: (botId: string | undefined, action: RoutineAction, intervalMinutes: number, target?: string) =>
    request<Routine>('/routines', { method: 'POST', body: { bot_id: botId, action, interval_minutes: intervalMinutes, ...(target ? { target } : {}) } }),
  toggleRoutine: (id: string, active: boolean) =>
    request<{ id: string; active: boolean }>(`/routines/${id}`, { method: 'POST', body: { active } }),
  createGoalRoutine: (input: RoutineGoalInput) =>
    request<Routine>('/routines', { method: 'POST', body: { ...input, action: 'run_goal', at: input.at || undefined } }),
  runRoutine: (id: string) => request<void>(`/routines/${id}/run`, { method: 'POST' }),
  deleteRoutine: (id: string) => request<void>(`/routines/${id}`, { method: 'DELETE' }),
  confirmRoutine: (messageId: number) =>
    request<Routine>(`/routine-proposals/${messageId}/confirm`, { method: 'POST' }),
  cancelRoutine: (messageId: number) => request<void>(`/routine-proposals/${messageId}/cancel`, { method: 'POST' }),
  createWatch: (input: WatchInput) =>
    request<{ watch: Watch; key: string | null }>('/watches', { method: 'POST', body: input }),
  confirm: (id: string) => request<{ id: string }>(`/proposals/${id}/confirm`, { method: 'POST' }),
  watches: (signal?: AbortSignal) => request<{ watches: Watch[]; alerts: WatchAlert[] }>('/watches', { signal }),
  confirmWatch: (messageId: number) =>
    request<{ watch: Watch; key: string | null }>(`/watch-proposals/${messageId}/confirm`, { method: 'POST' }),
  cancelWatch: (messageId: number) => request<void>(`/watch-proposals/${messageId}/cancel`, { method: 'POST' }),
  updateWatch: (id: string, change: { active?: boolean; urgent_when?: string; interval_minutes?: number }) =>
    request<Watch>(`/watches/${id}`, { method: 'POST', body: change }),
  desktopLatestRelease: (signal?: AbortSignal) =>
    request<{ version: string | null; windows_url: string; linux_url: string; page_url: string }>(
      '/desktop/latest-release', { signal }),
  desktopDeviceInfo: (userCode: string, signal?: AbortSignal) =>
    request<{ name: string; platform: string; expires_at: string }>(
      `/desktop/device/info?user_code=${encodeURIComponent(userCode)}`, { signal }),
  desktopDeviceAuthorize: (userCode: string) =>
    request<{ machine_id: string; name: string }>('/desktop/device/authorize',
      { method: 'POST', body: { user_code: userCode } }),
  desktopMachines: (signal?: AbortSignal) => request<DesktopMachine[]>('/desktop/machines', { signal }),
  createDesktopMachine: (body: { name: string; platform: string; app_version: string }) =>
    request<DesktopMachineCreated>('/desktop/machines', { method: 'POST', body }),
  deleteDesktopMachine: (id: string) =>
    request<void>(`/desktop/machines/${id}`, { method: 'DELETE' }),
  mcpServers: (signal?: AbortSignal) => request<McpServer[]>('/mcp/servers', { signal }),
  addMcpServer: (input: McpServerInput) => request<McpServer>('/mcp/servers', { method: 'POST', body: input }),
  updateMcpServer: (id: string, input: McpServerInput) => request<McpServer>(`/mcp/servers/${id}`, { method: 'POST', body: input }),
  syncMcpServer: (id: string) => request<McpServer>(`/mcp/servers/${id}/sync`, { method: 'POST' }),
  deleteMcpServer: (id: string) => request<void>(`/mcp/servers/${id}`, { method: 'DELETE' }),
  setBotMcp: (botId: string, serverIds: string[]) =>
    request<{ server_ids: string[] }>(`/bots/${botId}/mcp`, { method: 'POST', body: { server_ids: serverIds } }),
  deleteWatch: (id: string) => request<void>(`/watches/${id}`, { method: 'DELETE' }),
  watchKey: (id: string) => request<{ key: string; url: string }>(`/watches/${id}/key`, { method: 'POST' }),
  testWatch: (id: string) => request<{ queued: boolean }>(`/watches/${id}/test`, { method: 'POST' }),
  decideAlert: (eventId: number, status: 'resolved' | 'dismissed' | 'urgent') =>
    request<{ id: number; status: AlertStatus }>(`/watch-events/${eventId}`, { method: 'POST', body: { status } }),
  tasks: (signal?: AbortSignal) => request<Task[]>('/tasks', { signal }),
  cancel: (id: string) => request<void>(`/tasks/${id}/cancel`, { method: 'POST' }),
  notifications: (signal?: AbortSignal) => request<Notice[]>('/notifications', { signal }),
  read: (id: string) => request<void>(`/notifications/${id}/read`, { method: 'POST' }),
}

export function errorMessage(error: unknown) {
  return error instanceof ApiError ? error.message : 'Falha na conexão com o ZaiZai. Tente de novo.'
}

export function attachmentUrl(id: string) {
  return `/api/attachments/${id}`
}

export function voiceCallUrl(botId?: string) {
  const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
  const query = botId ? `?bot_id=${encodeURIComponent(botId)}` : ''
  return `${scheme}://${location.host}/api/voice/call${query}`
}

export function browserStreamUrl(botId: string, appId?: string) {
  const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
  const query = appId ? `?app_id=${encodeURIComponent(appId)}` : ''
  return `${scheme}://${location.host}/api/bots/${botId}/browser/stream${query}`
}
