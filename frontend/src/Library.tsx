import { Download, File, FileCode2, FileImage, FileSpreadsheet, FileText, FolderOpen, Music, Presentation, Search, Sparkles, Upload } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, attachmentUrl, ApiError, errorMessage } from './api'
import type { Attachment } from './api'
import { FilePreview } from './FilePreview'

const FILTERS = [
  { id: 'all', label: 'Tudo' },
  { id: 'generated', label: 'Gerados pelos bots' },
  { id: 'sent', label: 'Enviados por mim' },
  { id: 'image', label: 'Imagens' },
  { id: 'doc', label: 'Documentos' },
  { id: 'sheet', label: 'Planilhas' },
  { id: 'slides', label: 'Apresentações' },
  { id: 'media', label: 'Áudio e vídeo' },
  { id: 'text', label: 'Texto e código' },
] as const

type FilterId = (typeof FILTERS)[number]['id']

const PAGE_SIZE = 60
const dayFormat = new Intl.DateTimeFormat('pt-BR', { day: '2-digit', month: '2-digit', year: 'numeric' })
const sizeFormat = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1 })

function humanSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${sizeFormat.format(bytes / 1024)} KB`
  return `${sizeFormat.format(bytes / (1024 * 1024))} MB`
}

function iconFor(file: Attachment) {
  const ext = file.name.split('.').pop()?.toLowerCase() ?? ''
  if (file.mime.startsWith('image/')) return <FileImage size={20} />
  if (file.mime.startsWith('audio/') || file.mime.startsWith('video/')) return <Music size={20} />
  if (['xlsx', 'xls', 'ods', 'csv', 'tsv'].includes(ext)) return <FileSpreadsheet size={20} />
  if (['pptx', 'ppt', 'odp'].includes(ext)) return <Presentation size={20} />
  if (['md', 'json', 'py', 'html', 'htm', 'xml', 'log'].includes(ext) || file.mime.startsWith('text/')) return <FileCode2 size={20} />
  if (['pdf', 'doc', 'docx', 'odt', 'txt'].includes(ext)) return <FileText size={20} />
  return <File size={20} />
}

function dayLabel(iso?: string) {
  if (!iso) return 'Sem data'
  const date = new Date(iso)
  const today = new Date()
  const sameDay = (a: Date, b: Date) => a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate()
  const yesterday = new Date(today)
  yesterday.setDate(today.getDate() - 1)
  if (sameDay(date, today)) return 'Hoje'
  if (sameDay(date, yesterday)) return 'Ontem'
  return dayFormat.format(date)
}

/** Biblioteca da pessoa: todo arquivo enviado ou gerado pelos bots, com busca e preview. */
export function LibraryView({ onExpired }: { onExpired: () => void }) {
  const [items, setItems] = useState<Attachment[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<FilterId>('all')
  const [preview, setPreview] = useState<Attachment | null>(null)
  const requestId = useRef(0)

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(search.trim()), 350)
    return () => window.clearTimeout(timer)
  }, [search])

  useEffect(() => {
    const controller = new AbortController()
    const id = ++requestId.current
    api.library({ q: query, kind: filter === 'all' ? '' : filter, limit: PAGE_SIZE, offset: 0 }, controller.signal)
      .then(result => {
        if (controller.signal.aborted || requestId.current !== id) return
        setItems(result.items)
        setTotal(result.total)
        setError('')
      })
      .catch((failure: unknown) => {
        if (controller.signal.aborted || requestId.current !== id) return
        if (failure instanceof ApiError && failure.status === 401) onExpired()
        else setError(errorMessage(failure))
      })
      .finally(() => { if (requestId.current === id) setLoading(false) })
    return () => controller.abort()
  }, [query, filter, onExpired])

  async function loadMore() {
    if (loadingMore || items.length >= total) return
    setLoadingMore(true)
    try {
      const result = await api.library({
        q: query, kind: filter === 'all' ? '' : filter, limit: PAGE_SIZE, offset: items.length,
      })
      setItems(current => [...current, ...result.items])
      setTotal(result.total)
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(errorMessage(failure))
    } finally {
      setLoadingMore(false)
    }
  }

  const grouped = new Map<string, Attachment[]>()
  for (const item of items) {
    const label = dayLabel(item.created_at)
    grouped.set(label, [...(grouped.get(label) ?? []), item])
  }

  return <section className="list-page library-page">
    <h1>Biblioteca</h1>
    <p className="page-intro">Tudo o que você enviou e o que os bots geraram, em um lugar só. Abra para ver, baixe quando precisar.</p>
    <div className="library-tools">
      <form className="marketplace-search" onSubmit={event => event.preventDefault()}>
        <input aria-label="Buscar na biblioteca" placeholder="Buscar por nome do arquivo…" value={search}
          maxLength={120} onChange={event => { setSearch(event.target.value); setLoading(true) }} />
        <button type="submit" className="icon-button" aria-label="Buscar"><Search size={18} /></button>
      </form>
      <div className="marketplace-tabs library-filters" role="group" aria-label="Filtrar arquivos">
        {FILTERS.map(option => <button key={option.id} type="button" className="secondary small"
          aria-pressed={filter === option.id} onClick={() => { setFilter(option.id); setLoading(true) }}>{option.label}</button>)}
      </div>
    </div>
    {error && <p className="feedback" role="alert">{error}</p>}
    {loading ? <p role="status" className="loading">Carregando arquivos…</p>
      : items.length === 0 ? <div className="empty-state library-empty">
        <span className="empty-icon"><FolderOpen size={22} /></span>
        <h2>Nada por aqui ainda</h2>
        <p>Arquivos que você anexar no chat e os que os bots gerarem (documentos, planilhas, imagens) aparecem aqui.</p>
      </div>
      : <>
        <p className="muted library-count">{total} {total === 1 ? 'arquivo' : 'arquivos'}</p>
        {[...grouped.entries()].map(([label, files]) => <section key={label} className="library-group">
          <h2>{label}</h2>
          <ul className="library-list">
            {files.map(file => <li key={file.id} className="library-item">
              <button type="button" className="library-open" onClick={() => setPreview(file)}
                aria-label={`Abrir ${file.name}`}>
                <span className="plugin-icon library-icon">{iconFor(file)}</span>
                <span className="library-meta">
                  <strong>{file.name}</strong>
                  <small>{humanSize(file.size)}{file.bot_name ? ` · ${file.bot_name}` : ''}</small>
                </span>
              </button>
              <span className={`status-pill ${file.origin === 'generated' ? 'ok' : 'soon'}`}>
                {file.origin === 'generated' ? <><Sparkles size={12} /> gerado</> : file.origin === 'sent' ? <><Upload size={12} /> enviado</> : 'arquivo'}
              </span>
              <a className="icon-button" href={attachmentUrl(file.id)} download={file.name}
                aria-label={`Baixar ${file.name}`} title="Baixar"><Download size={17} /></a>
            </li>)}
          </ul>
        </section>)}
        {items.length < total && <div className="template-actions">
          <button type="button" className="secondary" disabled={loadingMore} onClick={() => void loadMore()}>
            {loadingMore ? 'Carregando…' : `Carregar mais (${items.length} de ${total})`}
          </button>
        </div>}
      </>}
    {preview && <FilePreview file={preview} close={() => setPreview(null)} />}
  </section>
}
