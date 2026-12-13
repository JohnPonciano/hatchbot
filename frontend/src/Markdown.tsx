import { useEffect, useRef, useState } from 'react'
import { Copy, Download } from 'lucide-react'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { copyMessageText } from './MessageActions'
import { tableCsv } from './csv'

const components: Components = {
  pre: function CodeBlock({ children }) {
    const block = useRef<HTMLPreElement>(null)
    const [status, setStatus] = useState('')
    const timer = useRef<number | undefined>(undefined)
    useEffect(() => () => window.clearTimeout(timer.current), [])

    async function copy() {
      if (!block.current) return
      try {
        await copyMessageText(block.current.textContent.replace(/\n$/, ''))
        setStatus('Copiado')
      } catch {
        setStatus('Erro ao copiar')
      }
      window.clearTimeout(timer.current)
      timer.current = window.setTimeout(() => setStatus(''), 2200)
    }

    return <div>
      <button className="markdown-action" type="button" onClick={copy}>
        <Copy size={14} aria-hidden="true" /><span aria-live="polite">{status || 'Copiar código'}</span>
      </button>
      <pre ref={block}>{children}</pre>
    </div>
  },
  table: function DataTable({ children }) {
    const table = useRef<HTMLTableElement>(null)

    function download() {
      if (!table.current) return
      const rows = Array.from(table.current.rows, row => Array.from(row.cells, cell => cell.innerText))
      const link = document.createElement('a')
      link.href = URL.createObjectURL(new Blob([tableCsv(rows)], { type: 'text/csv;charset=utf-8' }))
      link.download = 'tabela.csv'
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(link.href), 1000)
    }

    return <div>
      <button className="markdown-action" type="button" onClick={download}>
        <Download size={14} aria-hidden="true" />Baixar CSV
      </button>
      <table ref={table}>{children}</table>
    </div>
  },
}

export function Markdown({ text }: { text: string }) {
  return <div className="markdown"><ReactMarkdown components={components} remarkPlugins={[remarkGfm]}>{text}</ReactMarkdown></div>
}
