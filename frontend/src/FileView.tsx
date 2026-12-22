import { Suspense, use } from 'react'
import type { Attachment, Message } from './api'
import { readCsv } from './csv'
import { Markdown } from './Markdown'
import { DataView } from './ToolData'
import { readData } from './readable'

const CSV_ROWS = 1000
const HIGHLIGHT_LIMIT = 200_000
export const TEXT_LIMIT = 500_000

const languages: Record<string, string> = {
  py: 'python', js: 'javascript', jsx: 'javascript', ts: 'typescript', tsx: 'typescript', json: 'json', html: 'xml', htm: 'xml', xml: 'xml', svg: 'xml',
  css: 'css', sql: 'sql', sh: 'bash', md: 'markdown', markdown: 'markdown', yml: 'yaml', yaml: 'yaml', java: 'java', go: 'go', rs: 'rust', php: 'php', rb: 'ruby',
}

export const extension = (file: Attachment) => file.name.split('.').pop()?.toLowerCase() ?? ''

export function decode(bytes: Uint8Array) {
  // Planilha exportada no Excel em português costuma vir em windows-1252, não em UTF-8.
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes)
  } catch {
    return new TextDecoder('windows-1252').decode(bytes)
  }
}

function kindOf(file: Attachment, text = '') {
  const ext = extension(file)
  if (ext === 'csv' || ext === 'tsv') return 'table'
  if (ext === 'md' || ext === 'markdown' || file.mime === 'text/markdown') return 'markdown'
  // HTML entregue como .txt (pedido antigo): reconhece pelo começo do conteúdo.
  if (ext === 'html' || ext === 'htm' || file.mime === 'text/html' || /^\s*(<!doctype\s+html|<html[\s>])/i.test(text)) return 'html'
  if (ext === 'json') return 'data'
  return ext === 'txt' || ext === 'log' ? 'prose' : 'code'
}

/** Todos os arquivos da conversa, na ordem em que chegaram, incluindo o que está aberto. */
export function conversationFiles(messages: Message[], open: Attachment) {
  const files = new Map<string, Attachment>()
  for (const { payload } of messages) {
    if (payload && 'attachments' in payload) payload.attachments?.forEach(file => files.set(file.id, file))
  }
  if (!files.has(open.id)) files.set(open.id, open)
  return [...files.values()]
}

/** Arquivos que têm um jeito bonito de ver e um texto por trás. */
export const hasTwoModes = (file: Attachment, text?: string) => ['table', 'markdown', 'html', 'data'].includes(kindOf(file, text))

function CsvTable({ text }: { text: string }) {
  const rows = readCsv(text, CSV_ROWS + 2)
  const [head = [], ...body] = rows
  const width = Math.max(0, ...rows.map(row => row.length))
  const columns = Array.from({ length: width }, (_, index) => index)
  const numeric = columns.map(column => body.some(row => row[column]) && body.every(row => !row[column] || /^\s*(R\$\s*)?-?[\d.,]+\s*%?\s*$/.test(row[column])))
  return <div className="preview-surface csv-preview">
    <table>
      <thead><tr><th aria-label="Linha" />{columns.map(column => <th key={column} className={numeric[column] ? 'number' : undefined}>{head[column]}</th>)}</tr></thead>
      <tbody>{body.slice(0, CSV_ROWS).map((row, index) => <tr key={index}><th scope="row">{index + 2}</th>
        {columns.map(column => <td key={column} className={numeric[column] ? 'number' : undefined}>{row[column]}</td>)}</tr>)}</tbody>
    </table>
    {body.length > CSV_ROWS && <p className="preview-note">Mostrando as primeiras {CSV_ROWS.toLocaleString('pt-BR')} linhas. Baixe o arquivo para ver tudo.</p>}
  </div>
}

let highlighter: Promise<typeof import('highlight.js').default | null> | undefined
// Sem o destaque de cores (rede caiu, por exemplo), o código aparece liso.
const loadHighlighter = () => highlighter ??= import('highlight.js/lib/common').then(module => module.default, () => null)

function Highlighted({ text, language }: { text: string; language: string }) {
  const library = use(loadHighlighter())
  if (!library?.getLanguage(language)) return <code>{text}</code>
  // O highlight.js escapa o texto do arquivo: só entram os <span> das cores.
  return <code dangerouslySetInnerHTML={{ __html: library.highlight(text, { language }).value }} />
}

function CodeView({ text, ext }: { text: string; ext: string }) {
  const lines = text.replace(/\n$/, '').split('\n').length
  const language = text.length <= HIGHLIGHT_LIMIT ? languages[ext] : undefined
  return <div className="code-view">
    <pre className="code-lines" aria-hidden="true">{Array.from({ length: lines }, (_, index) => index + 1).join('\n')}</pre>
    <pre tabIndex={0} aria-label="Código">{language ? <Suspense fallback={<code>{text}</code>}><Highlighted text={text} language={language} /></Suspense> : <code>{text}</code>}</pre>
  </div>
}

export function TextView({ file, text, partial, code }: { file: Attachment; text: string; partial: boolean; code: boolean }) {
  const kind = kindOf(file, text)
  const data = kind === 'data' ? readData(text) : undefined
  if (kind === 'table' && !code) return <CsvTable text={text} />
  if (kind === 'html' && !code) return <iframe className="preview-html" sandbox="allow-scripts" srcDoc={text} title={`Prévia de ${file.name}`} />
  return <div className="preview-surface">
    {kind === 'markdown' && !code ? <article className="file-markdown"><Markdown text={text} /></article>
      : data && !code ? <div className="file-data"><DataView data={data} /></div>
        : kind === 'prose' ? <div className="file-prose">{text}</div>
          : <CodeView text={data ? JSON.stringify(data, null, 2) : text} ext={kind === 'html' ? 'html' : extension(file)} />}
    {partial && <p className="preview-note">Mostrando só o começo. Baixe o arquivo para ver tudo.</p>}
  </div>
}
