import { useEffect, useEffectEvent, useRef, useState } from 'react'
import type { CSSProperties, KeyboardEvent, PointerEvent } from 'react'
import { createPortal } from 'react-dom'
import type { PDFDocumentProxy, RenderTask } from 'pdfjs-dist'
import { Check, ChevronDown, Code2, Copy, Download, Eye, Maximize2, MessageSquarePlus, Minimize2, RotateCw, X } from 'lucide-react'
import { attachmentUrl, type Attachment } from './api'
import { FileIcon, fileSize } from './FileIcon'
import { copyMessageText } from './MessageActions'
import { TEXT_LIMIT, decode, extension, hasTwoModes, TextView } from './FileView'
import './tools.css'

/** Todas as páginas em sequência, como em qualquer leitor. Só desenha as que estão perto da tela. */
async function showPdf(doc: PDFDocumentProxy, surface: HTMLElement, signal: AbortSignal, setPage: (page: number) => void) {
  const first = (await doc.getPage(1)).getViewport({ scale: 1 })
  signal.throwIfAborted()
  const tasks = new Map<Element, RenderTask>()
  const visible = new Map<number, number>()
  async function draw(canvas: HTMLCanvasElement) {
    const page = await doc.getPage(Number(canvas.dataset.page))
    const base = page.getViewport({ scale: 1 })
    canvas.style.aspectRatio = `${base.width} / ${base.height}`
    if (signal.aborted || !canvas.dataset.near || tasks.has(canvas)) return
    const viewport = page.getViewport({ scale: Math.min(canvas.clientWidth * Math.max(devicePixelRatio, 1.5), 2200) / base.width })
    canvas.width = viewport.width
    canvas.height = viewport.height
    const task = page.render({ canvas, viewport })
    tasks.set(canvas, task)
    await task.promise
  }
  const near = new IntersectionObserver(entries => entries.forEach(({ target, isIntersecting }) => {
    const canvas = target as HTMLCanvasElement
    if (isIntersecting) {
      canvas.dataset.near = 'sim'
      // Página cancelada ao rolar rápido não é erro: ela desenha de novo quando voltar.
      draw(canvas).catch(() => undefined)
    } else if (canvas.dataset.near) {
      delete canvas.dataset.near
      tasks.get(canvas)?.cancel()
      tasks.delete(canvas)
      canvas.width = canvas.height = 0
    }
  }), { root: surface, rootMargin: '100% 0px' })
  const current = new IntersectionObserver(entries => {
    entries.forEach(({ target, intersectionRect }) => visible.set(Number((target as HTMLElement).dataset.page), intersectionRect.height))
    const [top] = [...visible].sort((one, other) => other[1] - one[1] || one[0] - other[0])
    if (top) setPage(top[0])
  }, { root: surface, threshold: [0, .25, .5, .75, 1] })
  for (let number = 1; number <= doc.numPages; number++) {
    const canvas = document.createElement('canvas')
    canvas.className = 'pdf-sheet'
    canvas.dataset.page = String(number)
    canvas.style.aspectRatio = `${first.width} / ${first.height}`
    canvas.setAttribute('role', 'img')
    canvas.setAttribute('aria-label', `Página ${number}`)
    surface.append(canvas)
    near.observe(canvas)
    current.observe(canvas)
  }
  return () => { near.disconnect(); current.disconnect(); tasks.forEach(task => task.cancel()) }
}

function DocumentView({ file, code, onText }: { file: Attachment; code: boolean; onText: (text: string) => void }) {
  const deliver = useEffectEvent(onText)
  const host = useRef<HTMLDivElement>(null)
  const [status, setStatus] = useState('Abrindo arquivo…')
  const [page, setPage] = useState(1)
  const [total, setTotal] = useState(0)
  const [body, setBody] = useState<{ text: string; partial: boolean } | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    const container = document.createElement('div')
    container.className = 'preview-surface'
    host.current!.append(container)
    const release: (() => void)[] = []

    async function load() {
      const response = await fetch(attachmentUrl(file.id), { signal })
      if (!response.ok) throw new Error()
      const bytes = new Uint8Array(await response.arrayBuffer())
      signal.throwIfAborted()
      const ext = extension(file)
      if (ext === 'pdf' || file.mime === 'application/pdf') {
        const [lib, worker] = await Promise.all([import('pdfjs-dist'), import('pdfjs-dist/build/pdf.worker.min.mjs?url')])
        signal.throwIfAborted()
        lib.GlobalWorkerOptions.workerSrc = worker.default
        const task = lib.getDocument({ data: bytes, useWasm: false })
        release.push(() => void task.destroy())
        const doc = await task.promise
        signal.throwIfAborted()
        container.classList.add('pdf-preview')
        release.unshift(await showPdf(doc, container, signal, setPage))
        setTotal(doc.numPages)
      } else if (['pptx', 'docx', 'xlsx'].includes(ext)) {
        const Viewer = ext === 'pptx' ? (await import('@silurus/ooxml/pptx')).PptxScrollViewer
          : ext === 'docx' ? (await import('@silurus/ooxml/docx')).DocxScrollViewer
          : (await import('@silurus/ooxml/xlsx')).XlsxViewer
        signal.throwIfAborted()
        const viewer = new Viewer(container)
        release.push(() => viewer.destroy())
        await viewer.load(bytes.buffer)
      } else if (file.mime.startsWith('text/') || ['txt','md','markdown','json','xml','log','html','htm','py','csv','tsv'].includes(ext)) {
        const text = decode(bytes)
        setBody({ text: text.slice(0, TEXT_LIMIT), partial: text.length > TEXT_LIMIT })
        deliver(text)
      } else throw new Error()
      if (!signal.aborted) setStatus('')
    }
    load().catch(() => {
      if (!signal.aborted) setStatus('Prévia indisponível. Baixe o arquivo para abrir.')
    })
    return () => { controller.abort(); release.forEach(run => run()); container.remove() }
  }, [file])

  if (body) return <TextView file={file} text={body.text} partial={body.partial} code={code} />
  return <div className="preview-host">
    <div ref={host} className="preview-mount" />
    {status && <p role="status">{status}</p>}
    {total > 1 && <span className="preview-count" aria-live="polite">{page} de {total}</span>}
  </div>
}

const WIDTH_KEY = 'dot-file-panel-width'
const MIN_WIDTH = 380

/** Largura que cabe ao lado da conversa, entre o mínimo do painel e o mínimo do chat. */
const clampWidth = (width: number) => Math.round(Math.max(MIN_WIDTH, Math.min(width, innerWidth - 700)))

function savedWidth() {
  try {
    return clampWidth(Number(localStorage.getItem(WIDTH_KEY)) || innerWidth * .46)
  } catch {
    return clampWidth(innerWidth * .46)
  }
}

/** Mesmo nome na conversa é o mesmo arquivo refeito: vira versão 1, 2, 3… */
function versionsOf(file: Attachment, files: Attachment[]) {
  const same = files.filter(item => item.name === file.name)
  return { number: same.findIndex(item => item.id === file.id) + 1, total: same.length }
}

const EXPORTS: Record<string, [string, string][]> = {
  md: [['pdf', 'PDF'], ['docx', 'Word']], markdown: [['pdf', 'PDF'], ['docx', 'Word']], txt: [['pdf', 'PDF'], ['docx', 'Word']],
  csv: [['xlsx', 'Excel']], tsv: [['xlsx', 'Excel']],
}

/** Painel lateral de arquivos: fica ao lado da conversa no computador e ocupa a tela no celular. */
export function FilePreview({ file, files = [file], open, ask, close }: {
  file: Attachment; files?: Attachment[]; open?: (file: Attachment) => void; ask?: (file: Attachment) => void; close: () => void
}) {
  const panel = useRef<HTMLElement>(null)
  const [wide, setWide] = useState(false)
  const [width, setWidth] = useState(savedWidth)
  const [menu, setMenu] = useState<'files' | 'download' | null>(null)
  const [code, setCode] = useState(false)
  const [turn, setTurn] = useState(0)
  const [loaded, setLoaded] = useState<{ id: string; text: string }>()
  const [copied, setCopied] = useState('')
  const url = attachmentUrl(file.id)
  const ext = extension(file)
  const text = loaded?.id === file.id ? loaded.text : undefined
  const media = /^(image|video|audio)\//.test(file.mime)
  const { number, total } = versionsOf(file, files)
  const exports = EXPORTS[ext] ?? []
  const dismiss = useEffectEvent(() => { if (menu) setMenu(null); else close() })

  useEffect(() => {
    const before = document.activeElement as HTMLElement | null
    panel.current!.focus({ preventScroll: true })
    function onKey(event: globalThis.KeyboardEvent) {
      if (event.key === 'Escape' && !event.defaultPrevented && !document.querySelector('dialog[open]')) dismiss()
    }
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('keydown', onKey); before?.focus?.({ preventScroll: true }) }
  }, [])

  function resize(next: number) {
    const value = clampWidth(next)
    setWidth(value)
    try { localStorage.setItem(WIDTH_KEY, String(value)) } catch { /* sem armazenamento: vale só agora */ }
  }

  function drag(event: PointerEvent<HTMLDivElement>) {
    if (event.currentTarget.hasPointerCapture(event.pointerId)) resize(innerWidth - event.clientX)
  }

  function nudge(event: KeyboardEvent) {
    const step = event.key === 'ArrowLeft' ? 32 : event.key === 'ArrowRight' ? -32 : 0
    if (step) { event.preventDefault(); resize(width + step) }
  }

  async function copy() {
    try {
      await copyMessageText(text ?? '')
      setCopied('Copiado')
    } catch {
      setCopied('Não deu para copiar')
    }
    window.setTimeout(() => setCopied(''), 2000)
  }

  function pick(next: Attachment) {
    setMenu(null)
    setCode(false)
    open?.(next)
  }

  return createPortal(<aside ref={panel} tabIndex={-1} className={'file-panel' + (wide ? ' expanded' : '')} aria-label={`Arquivo ${file.name}`}
    style={{ '--file-panel': `${width}px` } as CSSProperties}>
    <style>{`:root { --panel-space: ${wide ? 0 : width}px }`}</style>
    <div className="panel-grip" role="separator" aria-orientation="vertical" aria-label="Largura do painel" tabIndex={0}
      aria-valuenow={width} aria-valuemin={MIN_WIDTH} aria-valuemax={Math.max(MIN_WIDTH, innerWidth - 700)} onKeyDown={nudge}
      onPointerDown={event => event.currentTarget.setPointerCapture(event.pointerId)} onPointerMove={drag} />
    <header className="panel-bar">
      {hasTwoModes(file, text) && <div className="panel-modes" role="group" aria-label="Modo de prévia">
        <button type="button" aria-pressed={!code} aria-label="Visual" title="Visual" onClick={() => setCode(false)}><Eye size={16} /></button>
        <button type="button" aria-pressed={code} aria-label="Código" title="Código" onClick={() => setCode(true)}><Code2 size={16} /></button>
      </div>}
      <button type="button" className="panel-title" disabled={files.length < 2} aria-haspopup="menu" aria-expanded={menu === 'files'}
        title={file.name} onClick={() => setMenu(menu === 'files' ? null : 'files')}>
        <strong>{file.name.replace(/\.[^.]+$/, '')}</strong><span>{ext.toUpperCase()}{total > 1 && ` · v${number}`}</span>
        {files.length > 1 && <ChevronDown size={15} aria-hidden="true" />}
      </button>
      <div className="panel-actions">
        {ask && <button type="button" onClick={() => ask(file)} aria-label="Pedir mudança" title="Pedir mudança neste arquivo"><MessageSquarePlus size={17} /></button>}
        {text !== undefined && <button type="button" onClick={() => void copy()} aria-label={copied || 'Copiar conteúdo'} title={copied || 'Copiar conteúdo'}>
          {copied === 'Copiado' ? <Check size={17} /> : <Copy size={17} />}</button>}
        {exports.length ? <button type="button" aria-haspopup="menu" aria-expanded={menu === 'download'} aria-label="Baixar arquivo" title="Baixar"
          onClick={() => setMenu(menu === 'download' ? null : 'download')}><Download size={17} /></button>
          : <a href={url} download={file.name} aria-label="Baixar arquivo" title="Baixar"><Download size={17} /></a>}
        <button type="button" className="panel-reload" onClick={() => setTurn(turn + 1)} aria-label="Recarregar" title="Recarregar"><RotateCw size={16} /></button>
        <button type="button" className="panel-expand" onClick={() => setWide(!wide)} aria-label={wide ? 'Reduzir' : 'Tela cheia'} title={wide ? 'Reduzir' : 'Tela cheia'}>
          {wide ? <Minimize2 size={16} /> : <Maximize2 size={16} />}</button>
        <button type="button" onClick={close} aria-label="Fechar prévia" title="Fechar"><X size={19} /></button>
      </div>
      <span className="sr-only" role="status">{copied}</span>
    </header>
    {menu && <button type="button" className="panel-shade" aria-label="Fechar menu" tabIndex={-1} onClick={() => setMenu(null)} />}
    {menu === 'files' && <div className="panel-menu files" role="menu" aria-label="Arquivos da conversa">
      <p>Arquivos da conversa</p>
      {[...files].reverse().map(item => {
        const version = versionsOf(item, files)
        return <button key={item.id} type="button" role="menuitemradio" aria-checked={item.id === file.id} onClick={() => pick(item)}>
          <span className="attach-icon"><FileIcon name={item.name} mime={item.mime} /></span>
          <span className="attach-text"><strong>{item.name}</strong><small>{version.total > 1 && `Versão ${version.number} · `}{fileSize(item.size)}</small></span>
          {item.id === file.id && <Check size={16} aria-hidden="true" />}
        </button>
      })}
    </div>}
    {menu === 'download' && <div className="panel-menu download" role="menu" aria-label="Baixar como">
      <a role="menuitem" href={url} download={file.name} onClick={() => setMenu(null)}>Arquivo original (.{ext})</a>
      {exports.map(([format, label]) => <a key={format} role="menuitem" href={`${url}/export?format=${format}`} download onClick={() => setMenu(null)}>{label} (.{format})</a>)}
    </div>}
    <div className="panel-body" key={`${file.id}-${turn}`}>
      {!media ? <DocumentView file={file} code={code} onText={value => setLoaded({ id: file.id, text: value })} />
        : <div className="preview-media">{file.mime.startsWith('image/') ? <img src={url} alt={file.name} />
          : file.mime.startsWith('video/') ? <video src={url} controls /> : <audio src={url} controls />}</div>}
    </div>
  </aside>, document.body)
}
