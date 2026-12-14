import { Check, Code2, GitBranch, GitPullRequestArrow, HardDrive, TerminalSquare, Trash2, TriangleAlert, Upload } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api, errorMessage } from './api'
import type { DevAgent, DevPayload, MachineInfo } from './api'

const agentNames: Record<DevAgent, string> = { opencode: 'OpenCode', claude: 'Claude Code', codex: 'Codex', qwen: 'Qwen Code', demo: 'Demonstração' }

const statusText: Record<DevPayload['status'], string> = {
  queued: 'Na fila da máquina',
  running: 'Programando',
  review: 'Pronto para revisar',
  pushing: 'Subindo para o GitHub…',
  pushed: 'No GitHub',
  push_error: 'Não subiu',
  kept: 'Ficou só na máquina',
  done: 'Concluído sem mudanças',
  error: 'Deu erro',
}

/** Cartão do trabalho de código: progresso, arquivos alterados e a pergunta antes de subir. */
export function DevCard({ payload, approvalId, onChanged, report }: {
  payload: DevPayload; approvalId?: string | null; onChanged: () => void; report: (error: unknown) => void;
}) {
  const [busy, setBusy] = useState<string | null>(null)
  const live = payload.status === 'queued' || payload.status === 'running' || payload.status === 'pushing'

  async function decide(decision: 'approve' | 'reject', option?: 'base' | 'branch') {
    if (!approvalId) return
    setBusy(option ?? decision)
    try {
      await api.decide(approvalId, decision, option)
      onChanged()
    } catch (error) {
      report(error)
    } finally {
      setBusy(null)
    }
  }

  const result = payload.result
  return <div className={`card dev-card ${payload.status}`}>
    <div className="card-heading">
      <Code2 size={16} /><strong>{payload.repo || payload.label || 'Pasta de trabalho da empresa'}</strong>
      {payload.repo && <span className="dev-branch"><GitBranch size={12} /> {payload.branch}</span>}
    </div>
    <p className="card-summary">{payload.goal}</p>
    <small role="status" className={`dev-status ${payload.status}`}>
      {live && <span className="dev-pulse" />}
      {payload.status === 'done' && result?.local && result.changed ? 'Salvo na pasta da empresa' : statusText[payload.status]}{payload.step && live ? ` · ${payload.step}` : ''}
      {payload.status === 'pushed' && payload.target ? ` · ${payload.target}` : ''}
      {' · '}{agentNames[payload.agent]}
    </small>
    {live && payload.log && payload.log.length > 0 && <pre className="dev-log" aria-label="Saída da máquina">{payload.log.slice(-8).join('\n')}</pre>}
    {result && <>
      {result.files.length > 0 && <details className="dev-files" open={payload.status === 'review'}>
        <summary>{result.files.length} {result.files.length === 1 ? 'arquivo alterado' : 'arquivos alterados'}</summary>
        <ul>{result.files.slice(0, 40).map(file => <li key={file}><code>{file}</code></li>)}</ul>
      </details>}
      {result.workflows && <p className="dev-warning"><TriangleAlert size={14} /> Mexe em workflows do GitHub Actions. Revise antes de subir.</p>}
      {result.summary && <details className="dev-summary"><summary>O que o agente disse</summary><pre>{result.summary}</pre></details>}
    </>}
    {payload.status === 'review' && approvalId && <div className="card-actions dev-actions">
      <button className="primary small" disabled={!!busy} onClick={() => void decide('approve', 'base')}>
        <Upload size={15} /> {busy === 'base' ? 'Enviando…' : `Subir para ${payload.base}`}</button>
      <button className="secondary small" disabled={!!busy} onClick={() => void decide('approve', 'branch')}>
        <GitPullRequestArrow size={15} /> {busy === 'branch' ? 'Enviando…' : 'Só enviar a branch'}</button>
      <button className="text-button" disabled={!!busy} onClick={() => void decide('reject')}>Manter na máquina</button>
    </div>}
  </div>
}

/** Configuração da máquina de desenvolvimento, dentro das configurações do bot. */
export function MachineSection({ botId }: { botId: string }) {
  const [info, setInfo] = useState<MachineInfo | null>(null)
  const [repo, setRepo] = useState('')
  const [base, setBase] = useState('main')
  const [agent, setAgent] = useState<DevAgent>('opencode')
  const [github, setGithub] = useState('')
  const [key, setKey] = useState('')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    api.machine(botId, controller.signal).then(result => {
      if (controller.signal.aborted) return
      setInfo(result)
      if (result.config) {
        // Nasce do padrão do servidor mesmo na máquina padrão; repo/base só na configurada.
        setAgent(result.config.agent)
        if (!result.config.default) {
          setRepo(result.config.repo)
          setBase(result.config.base_branch)
        }
      }
    }).catch(failure => { if (!controller.signal.aborted) setError(errorMessage(failure)) })
    return () => controller.abort()
  }, [botId])

  async function save() {
    setBusy('save')
    setError('')
    setSaved(false)
    try {
      const config = await api.saveMachine(botId, {
        repo, base_branch: base.trim() || 'main', agent,
        ...(github.trim() ? { github_token: github.trim() } : {}),
        ...(key.trim() ? { agent_key: key.trim() } : {}),
      })
      setInfo(current => current ? { ...current, config } : current)
      setRepo(config.repo)
      setGithub('')
      setKey('')
      setSaved(true)
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy('')
    }
  }

  async function wipe() {
    if (!window.confirm('Apagar a máquina? Os arquivos dela, o repositório configurado e as chaves somem. O que já está no GitHub fica.')) return
    setBusy('wipe')
    setError('')
    try {
      await api.deleteMachine(botId)
      setInfo(current => current ? { ...current, config: null, status: { ...current.status, exists: false, disk_mb: 0, repos: [] } } : current)
      setRepo('')
      setGithub('')
      setKey('')
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy('')
    }
  }

  if (info === null) return <div className="drawer-section"><span className="drawer-label">Máquina de desenvolvimento</span>
    <p className="muted">{error || 'Carregando…'}</p></div>
  const usingDefault = !!info.config?.default
  const config = usingDefault ? null : info.config
  const serverModel = agent === 'opencode' || agent === 'qwen'
  const serverQwen = !!info.config?.default || (serverModel && info.config?.agent === agent && info.config.uses_workspace_key)
  const needsKey = agent !== 'demo' && !(serverModel && serverQwen) && !(config?.agent === agent && (config.has_agent_key || config.uses_workspace_key))
  // Fica dentro do formulário do bot: por isso uma div, com botão próprio que não envia o formulário.
  return <div className="drawer-section dev-machine">
    <span className="drawer-label">Máquina de desenvolvimento</span>
    <p className="muted dev-intro"><TerminalSquare size={14} /> Um computador só deste bot, com git, Node, Python e um agente de código.
      Ele programa numa branch nova e pergunta antes de subir qualquer coisa.</p>
    {usingDefault && <p className="dev-saved"><Check size={14} /> Pronta: este bot trabalha na pasta de trabalho da empresa com o {info.config?.agent_label ?? 'agent'} do servidor.
      Peça no chat “cria…” ou “implementa…”. Para programar num repositório do GitHub, preencha abaixo.</p>}
    {!info.configured && <p className="dev-warning"><TriangleAlert size={14} /> O servidor está com a máquina de desenvolvimento desligada (WORKSTATION_URL vazio). Dá para salvar a configuração agora.</p>}
    <label>Repositório no GitHub<input value={repo} placeholder="minha-empresa/site" onChange={event => setRepo(event.target.value)} /></label>
    <div className="dev-row">
      <label>Branch base<input value={base} placeholder="main" onChange={event => setBase(event.target.value)} /></label>
      <label>Agente<select value={agent} onChange={event => setAgent(event.target.value as DevAgent)}>
        <option value="opencode">OpenCode</option>
        <option value="qwen">Qwen Code</option>
        <option value="claude">Claude Code</option>
        <option value="codex">Codex</option>
        {info.demo_agent && <option value="demo">Demonstração</option>}
      </select></label>
    </div>
    <label>Token do GitHub {config?.has_github_token && <small>(salvo; deixe vazio para manter)</small>}
      <input type="password" autoComplete="off" value={github} placeholder={config?.has_github_token ? '••••••••' : 'github_pat_…'}
        onChange={event => setGithub(event.target.value)} /></label>
    <p className="muted dev-hint">Use um token fine-grained só deste repositório, com permissão de Contents (leitura e escrita). Só o gerenciador da máquina usa o token, no clone e no envio. O agente nunca vê.</p>
    {agent !== 'demo' && <label>{serverModel ? 'Chave da API compatível com OpenAI' : `Chave da ${agent === 'claude' ? 'Anthropic' : 'OpenAI'}`} {config?.has_agent_key && config.agent === agent ? <small>(salva)</small>
      : config?.uses_workspace_key && config.agent === agent ? <small>(usando a do servidor)</small> : null}
      <input type="password" autoComplete="off" value={key} placeholder={needsKey ? 'Obrigatória se Integrações não tiver uma' : serverModel && serverQwen && !config?.has_agent_key ? 'Opcional: usa a do servidor' : '••••••••'}
        onChange={event => setKey(event.target.value)} /></label>}
    {(config || usingDefault) && info.status.exists && <p className="muted dev-disk"><HardDrive size={13} /> {info.status.disk_mb} MB em uso{info.status.repos.length ? ` · ${info.status.repos.join(', ')}` : ''}{info.status.busy ? ' · trabalhando agora' : ''}</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
    {saved && <p className="dev-saved"><Check size={14} /> Salvo. Peça no chat: “implementa …”.</p>}
    <div className="dev-row">
      <button type="button" className="secondary small" disabled={!!busy || !repo.trim()} onClick={() => void save()}>{busy === 'save' ? 'Salvando…' : config ? 'Salvar máquina' : 'Ligar máquina'}</button>
      {config && <button type="button" className="text-button danger" disabled={!!busy} onClick={() => void wipe()}><Trash2 size={14} /> {busy === 'wipe' ? 'Apagando…' : 'Apagar máquina'}</button>}
    </div>
  </div>
}
