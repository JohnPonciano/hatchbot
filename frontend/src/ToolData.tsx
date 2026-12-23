import { useState } from 'react'
import type { ReactNode } from 'react'
import { ExternalLink, Video } from 'lucide-react'
import { Markdown } from './Markdown'
import { friendly, isLink, isRecord, labelOf, mainList, readData, rowOf } from './readable'
import type { Json, JsonRecord, Row } from './readable'
import './tools.css'

const FIRST = 6

function Link({ href, children }: { href: string; children: ReactNode }) {
  return <a href={href} target="_blank" rel="noreferrer noopener">{children} <ExternalLink size={12} aria-hidden="true" /></a>
}

/** Mostra os primeiros itens e um botão para o resto, para o cartão não tomar a conversa. */
function More<T>({ items, wrap, children }: { items: T[]; wrap: (rows: ReactNode) => ReactNode; children: (item: T, index: number) => ReactNode }) {
  const [shown, setShown] = useState(FIRST)
  const left = items.length - shown
  return <>
    {wrap(items.slice(0, shown).map(children))}
    {left > 0 && <button type="button" className="data-more" onClick={() => setShown(shown + 100)}>Ver mais {Math.min(left, 100)}</button>}
  </>
}

function DataRow({ row }: { row: Row }) {
  return <li>
    <div className="data-row-head">
      <strong>{row.url ? <Link href={row.url}>{row.title}</Link> : row.title}</strong>
      {row.when && <span>{row.when}</span>}
    </div>
    {row.details.length > 0 && <p className="data-meta">{row.details.map(([label, value]) => <span key={label}>{label}: {value}</span>)}</p>}
    {row.note && <p className="data-note">{row.note}</p>}
    {row.meeting && <p className="data-meta"><a href={row.meeting} target="_blank" rel="noreferrer noopener"><Video size={13} aria-hidden="true" /> Entrar na reunião</a></p>}
  </li>
}

function Value({ value, depth }: { value: Json; depth: number }): ReactNode {
  if (value === null || value === '') return <span className="muted">vazio</span>
  if (typeof value === 'boolean') return value ? 'Sim' : 'Não'
  if (typeof value === 'number') return value.toLocaleString('pt-BR')
  if (typeof value === 'string') return isLink(value) ? <Link href={value}>{value.replace(/^https?:\/\/(www\.)?/, '').slice(0, 60)}</Link> : friendly(value)
  if (Array.isArray(value) && value.every(item => typeof item !== 'object' || item === null)) return value.length ? value.map(item => friendly(String(item))).join(', ') : <span className="muted">nenhum</span>
  if (depth > 4) return <code>{JSON.stringify(value)}</code>
  return <DataView data={value} depth={depth + 1} />
}

function Records({ items, depth }: { items: JsonRecord[]; depth: number }) {
  const rows = items.map(rowOf)
  if (rows.every(row => row !== undefined)) return <More items={rows} wrap={list => <ul className="data-rows">{list}</ul>}>
    {(row, index) => <DataRow key={index} row={row} />}
  </More>
  const columns = [...new Set(items.flatMap(item => Object.keys(item)))]
  if (columns.length <= 8) return <More items={items} wrap={list => <div className="show-table-wrap"><table className="show-table">
    <thead><tr>{columns.map(column => <th key={column}>{labelOf(column)}</th>)}</tr></thead><tbody>{list}</tbody>
  </table></div>}>
    {(item, index) => <tr key={index}>{columns.map(column => <td key={column}><Value value={item[column] ?? null} depth={depth} /></td>)}</tr>}
  </More>
  return <More items={items} wrap={list => <>{list}</>}>
    {(item, index) => <DataView key={index} data={item} depth={depth + 1} />}
  </More>
}

/** Dados de uma ferramenta em lista, tabela ou ficha, em vez de JSON. */
export function DataView({ data, depth = 0 }: { data: JsonRecord | Json[]; depth?: number }) {
  const list = mainList(data)
  if (list) return list.length ? <Records items={list} depth={depth} /> : <p className="muted data-empty">Nada encontrado.</p>
  if (Array.isArray(data)) return <ul className="data-plain">{data.map((item, index) => <li key={index}><Value value={item} depth={depth} /></li>)}</ul>
  return <dl className="data-fields">{Object.entries(data).filter(([key]) => key !== 'event_id').map(([key, value]) => {
    const wide = typeof value === 'object' && value !== null && !(Array.isArray(value) && value.every(item => !isRecord(item)))
      || typeof value === 'string' && value.length > 90
    return <div key={key} className={wide ? 'wide' : undefined}><dt>{labelOf(key)}</dt><dd><Value value={value} depth={depth} /></dd></div>
  })}</dl>
}

export function ToolArguments({ value }: { value: JsonRecord }) {
  // Cartões antigos podem vir sem arguments: nunca derrubar o chat por isso.
  const { inicio, ...others } = value ?? {}
  // O banco reordena as chaves pelo tamanho: sem isto, "Até" vinha antes de "De".
  const data = inicio === undefined ? others : { inicio, ...others }
  return Object.keys(data).length ? <DataView data={data} /> : null
}

export function ToolResult({ text, failed }: { text: string; failed: boolean }) {
  const data = failed ? undefined : readData(text, true)
  return <div className={`tool-result${failed ? ' failed' : ''}`}>{data ? <DataView data={data} /> : <p className="tool-text">{text}</p>}</div>
}

/** Resposta do bot: quando ele devolve só dados crus, mostra a lista ou a tabela. */
export function ReplyText({ text }: { text: string }) {
  const data = readData(text)
  return data ? <DataView data={data} /> : <Markdown text={text} />
}
