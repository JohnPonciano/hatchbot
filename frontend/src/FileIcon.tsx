import { FileCode, FileSpreadsheet, FileText, Presentation } from 'lucide-react'

export function FileIcon({ name, mime }: { name: string; mime: string }) {
  const ext = name.toLowerCase().split('.').pop() ?? ''
  if (mime.includes('spreadsheet') || mime === 'text/csv' || /^(xlsx|xlsm|ods|csv|tsv)$/.test(ext)) return <FileSpreadsheet size={18} className="file-sheet" />
  if (mime.includes('presentation') || /^(pptx|odp)$/.test(ext)) return <Presentation size={18} className="file-slides" />
  if (mime.includes('wordprocessing') || /^(docx|odt)$/.test(ext)) return <FileText size={18} className="file-doc" />
  if (mime === 'application/pdf' || ext === 'pdf') return <FileText size={18} className="file-pdf" />
  if (/^(html?|json|xml|py|js|ts|css|sql)$/.test(ext)) return <FileCode size={18} className="file-code" />
  return <FileText size={18} className="file-text" />
}

export function fileSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1).replace('.', ',')} MB`
}
