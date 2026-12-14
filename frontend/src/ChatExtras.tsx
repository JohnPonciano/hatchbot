import { FilePreview } from './FilePreview'
import { useEffect, useRef, useState } from 'react'
import {
  CheckCircle2, Code2, ExternalLink, FileSpreadsheet, FileText, Globe, Hand, ImagePlus, Loader2, MousePointerClick, Paperclip, Plug, Presentation, Send, Square, WandSparkles, X,
} from 'lucide-react'
import { api, attachmentUrl, browserStreamUrl } from './api'
import type { Attachment, Bot, BrowsePayload, BrowserStatus, BuiltinPayload, UserExtras } from './api'
import { Creature } from './Egg'

export const IMAGE_ACCEPT = 'image/png,image/jpeg,image/webp,image/gif'
export const FILE_ACCEPT = [
  '.pdf', '.docx', '.xlsx', '.xlsm', '.pptx', '.odt', '.ods', '.odp',
  '.txt', '.csv', '.md', '.json', '.xml', '.tsv', '.log', '.html', 'application/pdf', 'text/*',
].join(',')
export const MAX_FILES = 6
const MAX_BYTES = 10 * 1024 * 1024

export type Pending = {
  key: string
  file: File
  preview?: string
  status: 'uploading' | 'ready' | 'error'
  attachment?: Attachment
  error?: string
}

export function isImage(mime: string) {
  return mime.startsWith('image/')
}

/** Ícone do arquivo: planilha, apresentação ou documento. */
export function FileIcon({ name, mime }: { name: string; mime: string }) {
  const lower = name.toLowerCase()
  if (mime.includes('spreadsheet') || mime === 'text/csv' || /\.(xlsx|xlsm|ods|csv|tsv)$/.test(lower)) return <FileSpreadsheet size={18} />
  if (mime.includes('presentation') || /\.(pptx|odp)$/.test(lower)) return <Presentation size={18} />
  return <FileText size={18} />
}

export function fileSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1).replace('.', ',')} MB`
}

/** Sobe cada arquivo assim que entra no compositor, como no ChatGPT e no Claude. */
export function useUploads(report: (error: unknown) => void) {
  const [files, setFiles] = useState<Pending[]>([])
  const previews = useRef(new Set<string>())
  useEffect(() => () => { for (const url of previews.current) URL.revokeObjectURL(url) }, [])

  function add(list: FileList | File[]) {
    const incoming = Array.from(list)
    const room = MAX_FILES - files.length
    if (incoming.length > room) report(new Error(`Envie até ${MAX_FILES} arquivos por mensagem.`))
    const accepted: Pending[] = incoming.slice(0, Math.max(room, 0)).map(file => {
      const preview = isImage(file.type) ? URL.createObjectURL(file) : undefined
      if (preview) previews.current.add(preview)
      const tooBig = file.size > MAX_BYTES
      return {
        key: `${file.name}-${file.size}-${Math.random().toString(36).slice(2)}`,
        file, preview,
        status: tooBig ? 'error' : 'uploading',
        error: tooBig ? 'Passa de 10 MB' : undefined,
      }
    })
    setFiles(current => [...current, ...accepted])
    for (const item of accepted) {
      if (item.status !== 'uploading') continue
      api.upload(item.file)
        .then(attachment => setFiles(now => now.map(entry => entry.key === item.key ? { ...entry, status: 'ready', attachment } : entry)))
        .catch((error: unknown) => setFiles(now => now.map(entry => entry.key === item.key
          ? { ...entry, status: 'error', error: error instanceof Error ? error.message : 'Falhou' } : entry)))
    }
  }

  function remove(key: string) {
    setFiles(current => current.filter(item => item.key !== key))
  }

  return { files, add, remove, clear: () => setFiles([]) }
}

export function PlusMenu({ bot, isPrimary, status, agent, plugins, onImages, onFiles, onCreateImage, onEditImage, onAgent, onPlugin, onDelegate, onClose }: {
  bot: Bot; isPrimary: boolean; status: BrowserStatus | null; agent: boolean; plugins: string[];
  onImages: () => void; onFiles: () => void; onCreateImage: () => void; onEditImage: () => void;
  onAgent: () => void; onPlugin: (id: string) => void;
  onDelegate?: () => void; onClose: () => void;
}) {
  const menu = useRef<HTMLDivElement>(null)
  useEffect(() => {
    function outside(event: PointerEvent) {
      if (menu.current && !menu.current.contains(event.target as Node)) onClose()
    }
    function escape(event: globalThis.KeyboardEvent) { if (event.key === 'Escape') onClose() }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', escape)
    menu.current?.querySelector<HTMLButtonElement>('button')?.focus()
    return () => { document.removeEventListener('pointerdown', outside); document.removeEventListener('keydown', escape) }
  }, [onClose])
  const apps = status?.apps ?? []
  return <div className="plus-menu" role="menu" aria-label="Adicionar à mensagem" ref={menu}>
    <button role="menuitem" onClick={onImages}><ImagePlus size={17} /><span>Fotos e imagens</span></button>
    <button role="menuitem" onClick={onCreateImage}><WandSparkles size={17} /><span>Gerar imagem</span></button>
    <button role="menuitem" onClick={onEditImage}><ImagePlus size={17} /><span>Editar imagem<small>Escolha uma foto e descreva a mudança</small></span></button>
    <button role="menuitem" onClick={onFiles}><Paperclip size={17} /><span>Arquivos<small>PDF, planilhas CSV, textos</small></span></button>
    {onDelegate && <button role="menuitem" onClick={onDelegate}>
      <Send size={17} /><span>Delegar tarefa</span>
    </button>}
    <div className="plus-divider" />
    <button role="menuitemcheckbox" aria-checked={agent} disabled={isPrimary} onClick={onAgent} className={agent ? 'checked' : ''}>
      <MousePointerClick size={17} />
      <span>Modo agente<small>{isPrimary ? 'Chame um bot com @ para ele navegar' : `${bot.name} consulta páginas no navegador`}</small></span>
      {agent && <CheckCircle2 size={16} className="plus-check" />}
    </button>
    <div className="plus-label"><Plug size={13} /> Plugins</div>
    {isPrimary ? <p className="plus-hint">Os plugins usam o navegador de um bot. Abra a conversa de um bot para usar.</p>
      : apps.length === 0 ? <p className="plus-hint">{status && !status.available ? 'Navegador dos bots fora do ar.' : 'Carregando apps…'}</p>
      : <div className="plus-apps">
        {apps.map(app => <button key={app.id} role="menuitemcheckbox" aria-checked={plugins.includes(app.id)}
          className={plugins.includes(app.id) ? 'checked' : ''} onClick={() => onPlugin(app.id)}>
          <span className={`app-dot ${app.connected ? 'on' : ''}`} />{app.name}
          {plugins.includes(app.id) && <CheckCircle2 size={14} className="plus-check" />}
        </button>)}
      </div>}
  </div>
}

export function ComposerExtras({ files, plugins, appName, agent, onRemoveFile, onRemovePlugin, onAgentOff }: {
  files: Pending[]; plugins: string[]; appName: (id: string) => string; agent: boolean;
  onRemoveFile: (key: string) => void; onRemovePlugin: (id: string) => void; onAgentOff: () => void;
}) {
  const [preview, setPreview] = useState<Attachment>()
  if (!files.length && !plugins.length && !agent) return null
  return <div className="composer-extras">
    {preview && <FilePreview file={preview} close={() => setPreview(undefined)} />}
    {files.map(item => <div key={item.key} className={`attach-chip ${item.status}`} title={item.error ?? item.file.name}>
      {item.preview ? <img src={item.preview} alt="" /> : <span className="attach-icon"><FileIcon name={item.file.name} mime={item.file.type} /></span>}
      {!item.preview && <span className="attach-text"><strong>{item.file.name}</strong><small>{item.error ?? fileSize(item.file.size)}</small></span>}
      {item.status === 'uploading' && <span className="attach-spinner"><Loader2 size={16} /></span>}
      {item.status === 'error' && item.preview && <span className="attach-failed">!</span>}
      {item.attachment && <button type="button" className="preview-trigger" aria-label={`Visualizar ${item.file.name}`}
        onClick={() => setPreview(item.attachment)} />}
      <button type="button" className="attach-remove" aria-label={`Remover ${item.file.name}`} onClick={() => onRemoveFile(item.key)}><X size={12} /></button>
    </div>)}
    {agent && <span className="tool-chip agent"><MousePointerClick size={14} /> Modo agente
      <button type="button" aria-label="Desligar modo agente" onClick={onAgentOff}><X size={12} /></button></span>}
    {plugins.map(id => <span key={id} className="tool-chip"><Plug size={13} /> {appName(id)}
      <button type="button" aria-label={`Remover ${appName(id)}`} onClick={() => onRemovePlugin(id)}><X size={12} /></button></span>)}
  </div>
}

export function isUserExtras(payload: unknown): payload is UserExtras {
  return typeof payload === 'object' && payload !== null
    && ('attachments' in payload || 'plugins' in payload || 'agent' in payload || 'source' in payload)
}

export function MessageExtras({ extras }: { extras: UserExtras }) {
  const [preview, setPreview] = useState<Attachment>()
  const images = extras.attachments?.filter(item => isImage(item.mime)) ?? []
  const others = extras.attachments?.filter(item => !isImage(item.mime)) ?? []
  return <div className="message-extras">
    {preview && <FilePreview file={preview} close={() => setPreview(undefined)} />}
    {images.length > 0 && <div className={`sent-images count-${Math.min(images.length, 3)}`}>
      {images.map(item => <a key={item.id} href={attachmentUrl(item.id)} onClick={event => { event.preventDefault(); setPreview(item) }} title={item.name}>
        <img src={attachmentUrl(item.id)} alt={item.name} loading="lazy" />
      </a>)}
    </div>}
    {others.map(item => <a key={item.id} className="sent-file" href={attachmentUrl(item.id)} onClick={event => { event.preventDefault(); setPreview(item) }}>
      <span className="attach-icon"><FileIcon name={item.name} mime={item.mime} /></span>
      <span className="attach-text"><strong>{item.name}</strong><small>{fileSize(item.size)}</small></span>
    </a>)}
    {(extras.agent || extras.plugins?.length) && <div className="sent-tools">
      {extras.agent && <span className="tool-chip agent"><MousePointerClick size={13} /> Modo agente</span>}
      {extras.plugins?.map(name => <span key={name} className="tool-chip"><Plug size={12} /> {name}</span>)}
    </div>}
  </div>
}

export function isBuiltin(payload: unknown): payload is BuiltinPayload {
  return typeof payload === 'object' && payload !== null && 'builtin_tool' in payload
}

/** O que a ferramenta embutida devolveu: galeria de imagens e o código que rodou. */
export function BuiltinOutput({ payload }: { payload: BuiltinPayload }) {
  const images = payload.found_images ?? []
  const runs = payload.code_runs ?? []
  const sources = payload.sources ?? []
  return <>
    {sources.length > 0 && <div className="found-sources" aria-label="Fontes da pesquisa">
      {sources.map(source => <a key={source.url} href={source.url} target="_blank" rel="noreferrer noopener" title={source.url}>
        {source.title || hostOf(source.url)} <ExternalLink size={11} />
      </a>)}
    </div>}
    {images.length > 0 && <div className="found-images">
      {images.map(image => <a key={image.url} href={image.page || image.url} target="_blank" rel="noreferrer noopener" title={image.title || image.url}>
        <img src={image.url} alt={image.title} loading="lazy" referrerPolicy="no-referrer"
          onError={event => { event.currentTarget.parentElement?.classList.add('broken') }} />
        <span>{image.title || hostOf(image.page || image.url)} <ExternalLink size={11} /></span>
      </a>)}
    </div>}
    {runs.map((run, index) => <details key={index} className="code-run">
      <summary><Code2 size={14} /> Código que rodei{runs.length > 1 ? ` (${index + 1})` : ''}</summary>
      <pre><code>{run.code}</code></pre>
      {run.output && <pre className="code-output"><code>{run.output}</code></pre>}
    </details>)}
  </>
}

function hostOf(url: string) {
  try { return new URL(url).hostname.replace(/^www\./, '') } catch { return url }
}

/** Tela do navegador do bot, só para assistir, atualizada ao vivo pela transmissão. */
export function BrowserThumb({ botId, label }: { botId: string; label: string }) {
  const image = useRef<HTMLImageElement>(null)
  const [live, setLive] = useState(false)
  useEffect(() => {
    const ws = new WebSocket(browserStreamUrl(botId))
    ws.onmessage = event => {
      if (typeof event.data !== 'string') return
      try {
        const message: unknown = JSON.parse(event.data)
        if (typeof message === 'object' && message !== null && 'type' in message && message.type === 'frame'
          && 'data' in message && typeof message.data === 'string' && image.current) {
          image.current.src = `data:image/jpeg;base64,${message.data}`
          setLive(true)
        }
      } catch { /* quadro incompleto: espera o próximo */ }
    }
    return () => { ws.onmessage = null; ws.close() }
  }, [botId])
  return <span className="browse-thumb">
    <img ref={image} alt={label} hidden={!live} />
    {!live && <span className="browse-thumb-wait"><Loader2 size={18} /> Conectando à tela…</span>}
    <span className="browse-live"><i /> AO VIVO</span>
  </span>
}

const titles: Record<BrowsePayload['status'], (name: string) => string> = {
  queued: name => `${name} está na fila para navegar`,
  running: name => `${name} está usando o navegador`,
  paused: () => 'Você assumiu o controle',
  done: name => `${name} terminou de navegar`,
  partial: name => `${name} coletou parte das informações`,
  ask: name => `${name} precisa de você`,
  stopped: () => 'Navegação interrompida',
  limit: name => `${name} pausou depois de muitos passos`,
  error: () => 'A navegação não deu certo',
}

export function BrowseCard({ payload, bot, onOpen, report }: {
  payload: BrowsePayload; bot: Bot | undefined; onOpen: (takeOver: boolean) => void; report: (error: unknown) => void;
}) {
  const [stopping, setStopping] = useState(false)
  const active = payload.status === 'running' || payload.status === 'paused'
  const botId = payload.bot_id ?? bot?.id
  async function stop() {
    if (!botId) return
    setStopping(true)
    try { await api.agent(botId, 'stop') } catch (error) { report(error) } finally { setStopping(false) }
  }
  return <div className={`browse-card status-${payload.status}`}>
    <div className="browse-head">
      {bot ? <Creature shape={bot.shape} color={bot.color} size={22} /> : <Globe size={18} />}
      <strong>{titles[payload.status](payload.bot_name)}</strong>
      {payload.status === 'running' && <span className="browse-pulse" aria-hidden="true" />}
    </div>
    <p className="browse-goal">{payload.goal}</p>
    {active && botId && <button type="button" className="browse-screen" onClick={() => onOpen(false)} aria-label={`Ver o navegador de ${payload.bot_name} ao vivo`}>
      <BrowserThumb botId={botId} label={`Tela do navegador de ${payload.bot_name}`} />
      <span className="browse-open">Clique para ver de perto</span>
    </button>}
    {active && payload.step && <p className="browse-step">{payload.status === 'running' ? <Loader2 size={14} className="spin" /> : <Hand size={14} />} {payload.step}</p>}
    {payload.steps.length > 0 && <details className="browse-steps" open={active && payload.steps.length <= 4}>
      <summary>{payload.steps.length} {payload.steps.length === 1 ? 'passo' : 'passos'}</summary>
      <ol>{payload.steps.map((step, index) => <li key={index}>{step}</li>)}</ol>
    </details>}
    {active && botId && <div className="browse-actions">
      {payload.status === 'running'
        ? <button type="button" className="take-control" onClick={() => onOpen(true)}><Hand size={15} /> Assumir controle</button>
        : <button type="button" className="take-control" onClick={() => onOpen(false)}><Hand size={15} /> Voltar ao navegador</button>}
      <button type="button" className="secondary" disabled={stopping} onClick={() => void stop()}><Square size={13} /> {stopping ? 'Parando…' : 'Parar'}</button>
    </div>}
    {!active && botId && <button type="button" className="text-button browse-reopen" onClick={() => onOpen(false)}><Globe size={15} /> Abrir o navegador</button>}
  </div>
}
