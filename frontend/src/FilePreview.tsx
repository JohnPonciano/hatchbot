import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Download, Expand, Shrink, X } from 'lucide-react'
import { attachmentUrl, type Attachment } from './api'
import { Markdown } from './Markdown'

function DocumentView({ file }: { file: Attachment }) {
  const host = useRef<HTMLDivElement>(null)
  const [status, setStatus] = useState('Abrindo arquivo…')
  const [page, setPage] = useState(1)
  const [total, setTotal] = useState(0)
  const [textBody, setTextBody] = useState<string | null>(null)
  const [rendered, setRendered] = useState(true)
  const ext = file.name.split('.').pop()?.toLowerCase() ?? ''
  const isMarkdown = ext === 'md' || ext === 'markdown' || file.mime === 'text/markdown'
  const isHtml = ext === 'html' || ext === 'htm' || file.mime === 'text/html'
  // HTML entregue como .txt (pedido antigo): reconhece pelo começo do conteúdo.
  const looksHtml = textBody !== null && /^\s*(<!doctype\s+html|<html[\s>])/i.test(textBody)
  const pdf = useRef<import('pdfjs-dist').PDFDocumentProxy | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    const container = document.createElement('div')
    container.className = 'preview-surface'
    host.current!.append(container)
    let release: (() => void) | undefined

    async function load() {
      const response = await fetch(attachmentUrl(file.id), { signal })
      if (!response.ok) throw new Error()
      const bytes = new Uint8Array(await response.arrayBuffer())
      signal.throwIfAborted()
      const ext = file.name.split('.').pop()?.toLowerCase() ?? ''
      if (ext === 'pdf' || file.mime === 'application/pdf') {
        const [lib, worker] = await Promise.all([import('pdfjs-dist'), import('pdfjs-dist/build/pdf.worker.min.mjs?url')])
        signal.throwIfAborted()
        lib.GlobalWorkerOptions.workerSrc = worker.default
        const task = lib.getDocument({ data: bytes, useWasm: false })
        release = () => { pdf.current = null; void task.destroy() }
        const doc = await task.promise
        signal.throwIfAborted()
        pdf.current = doc
        setTotal(doc.numPages)
      } else if (ext === 'csv' || ext === 'tsv') {
        const { XlsxSheetViewer } = await import('@silurus/ooxml/xlsx')
        signal.throwIfAborted()
        const canvas = document.createElement('canvas')
        container.append(canvas)
        const sheet = new XlsxSheetViewer(canvas)
        release = () => sheet.destroy()
        await sheet.load(bytes.buffer, { format: ext })
      } else if (['pptx', 'docx', 'xlsx'].includes(ext)) {
        const Viewer = ext === 'pptx' ? (await import('@silurus/ooxml/pptx')).PptxScrollViewer
          : ext === 'docx' ? (await import('@silurus/ooxml/docx')).DocxScrollViewer
          : (await import('@silurus/ooxml/xlsx')).XlsxViewer
        signal.throwIfAborted()
        const viewer = new Viewer(container)
        release = () => viewer.destroy()
        await viewer.load(bytes.buffer)
      } else if (file.mime.startsWith('text/') || ['txt','md','markdown','json','xml','log','html','htm','py'].includes(ext)) {
        setTextBody(new TextDecoder().decode(bytes.slice(0, 500000)) + (bytes.length > 500000 ? '\n… Prévia parcial' : ''))
      } else throw new Error()
      if (!signal.aborted) setStatus('')
    }
    load().catch(() => {
      if (!signal.aborted) setStatus('Prévia indisponível. Baixe o arquivo para abrir.')
    })
    return () => { controller.abort(); release?.(); container.remove() }
  }, [file.id, file.name, file.mime])

  useEffect(() => {
    const doc = pdf.current
    if (!doc || !total) return
    const canvas = document.createElement('canvas')
    canvas.className = 'pdf-sheet'
    host.current!.querySelector('.preview-surface')!.append(canvas)
    let task: import('pdfjs-dist').RenderTask | undefined
    doc.getPage(page).then(item => {
      if (!canvas.isConnected) return
      const base = item.getViewport({ scale: 1 })
      const viewport = item.getViewport({ scale: Math.min(1800 / base.width, 2800 / base.height) })
      canvas.width = viewport.width
      canvas.height = viewport.height
      task = item.render({ canvas, viewport })
      return task.promise
    }).catch(() => { if (canvas.isConnected) setStatus('Erro ao renderizar página.') })
    return () => { task?.cancel(); canvas.remove() }
  }, [page, total])

  return <>
    {(isMarkdown || isHtml || looksHtml) && textBody !== null && <div className="preview-mode-toggle" role="group" aria-label="Modo de prévia">
      <button type="button" className="secondary small" aria-pressed={rendered} onClick={() => setRendered(true)}>Renderizado</button>
      <button type="button" className="secondary small" aria-pressed={!rendered} onClick={() => setRendered(false)}>Código</button>
    </div>}
    {textBody !== null && (rendered && isMarkdown
      ? <div className="preview-surface file-markdown bubble"><Markdown text={textBody} /></div>
      : rendered && (isHtml || looksHtml)
        ? <iframe className="preview-html" sandbox="allow-scripts" srcDoc={textBody} title={`Prévia de ${file.name}`} />
        : <div className="preview-surface"><pre>{textBody}</pre></div>)}
    {textBody === null && <div className="preview-host">
      <div ref={host} className="preview-mount" />
      {status && <p role="status">{status}</p>}
    </div>}
    {total > 1 && <div className="preview-pages">
      <button disabled={page === 1} onClick={() => setPage(page - 1)}>Anterior</button>
      {page} / {total}
      <button disabled={page === total} onClick={() => setPage(page + 1)}>Próxima</button>
    </div>}
  </>
}

export function FilePreview({ file, close }: { file: Attachment; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [wide, setWide] = useState(false)
  const url = attachmentUrl(file.id)
  useEffect(() => {
    const element = dialog.current!
    element.showModal()
    return () => element.close()
  }, [])
  return createPortal(<dialog ref={dialog} className={'file-preview' + (wide ? ' expanded' : '')}
    aria-label={file.name} onCancel={close} onClick={event => { if (event.target === dialog.current) close() }}>
    <div className="preview-bar">
      <strong title={file.name}>{file.name}</strong>
      <a href={url} download={file.name} aria-label="Baixar arquivo" title="Baixar arquivo"><Download size={19} /></a>
      <button onClick={() => setWide(!wide)} aria-label={wide ? 'Reduzir' : 'Expandir'}>{wide ? <Shrink /> : <Expand />}</button>
      <button onClick={close} aria-label="Fechar prévia"><X /></button>
    </div>
    {file.mime.startsWith('image/') ? <img src={url} alt={file.name} />
      : file.mime.startsWith('video/') ? <video src={url} controls />
      : file.mime.startsWith('audio/') ? <audio src={url} controls />
      : <DocumentView file={file} />}
  </dialog>, document.body)
}
