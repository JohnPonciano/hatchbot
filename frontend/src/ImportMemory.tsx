import { Check, Copy, Import } from 'lucide-react'
import { useState } from 'react'
import { errorMessage } from './api'
import { importApi } from './goalsApi'
import type { ImportItem } from './goalsApi'
import { Modal } from './Spaces'
import './goals.css'

const request = `Liste tudo o que você guardou sobre mim e o meu trabalho, para eu levar a outro assistente.
Escreva um fato por linha, começando com "- ", em frases curtas e completas, em português.
Inclua: o que eu faço, minha empresa, clientes, preços, horários, preferências e como gosto das respostas.
Não inclua senhas, documentos nem dados de saúde. Não invente: se não tiver certeza, deixe de fora.`

/** Trazer a memória de outra IA: copiar o pedido, colar a resposta e escolher o que entra. */
export function ImportMemory({ onSaved }: { onSaved: () => void }) {
  const [open, setOpen] = useState(false)
  const [copied, setCopied] = useState(false)
  const [text, setText] = useState('')
  const [found, setFound] = useState<{ items: ImportItem[]; room: number } | null>(null)
  const [chosen, setChosen] = useState<string[]>([])
  const [saved, setSaved] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function run(work: () => Promise<void>) {
    setBusy(true)
    setError('')
    try {
      await work()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }
  function close() {
    setOpen(false)
    setText('')
    setFound(null)
  }
  const read = () => run(async () => {
    const result = await importApi.preview(text)
    setFound(result)
    setChosen(result.items.filter(item => !item.problem).slice(0, result.room).map(item => item.text))
  })
  const save = () => run(async () => {
    setSaved((await importApi.save(chosen)).saved)
    close()
    onSaved()
  })

  return <>
    <button type="button" className="secondary small import-open" onClick={() => { setSaved(null); setError(''); setOpen(true) }}><Import size={14} /> Trazer de outra IA</button>
    {saved !== null && <p className="integration-success" role="status"><Check size={16} /> {saved === 1 ? '1 fato guardado' : `${saved} fatos guardados`}.</p>}
    {open && <Modal label="Trazer memória de outra IA" className="goal-dialog import-dialog" onClose={close}>
      <h2>Trazer de outra IA</h2>
      {!found ? <>
        <p className="muted">Use o que o ChatGPT, o Gemini ou outra IA já sabe sobre você.</p>
        <ol><li>Copie o pedido e mande para a outra IA.
          <button type="button" className="secondary small" onClick={() => void navigator.clipboard.writeText(request).then(() => setCopied(true)).catch(() => setError('Não consegui copiar. Tente pelo navegador do computador.'))}>
            {copied ? <><Check size={14} /> Copiado</> : <><Copy size={14} /> Copiar pedido</>}</button></li>
          <li><label htmlFor="import-text">Cole a resposta dela aqui.</label></li></ol>
        <textarea id="import-text" rows={8} maxLength={60_000} value={text} onChange={event => setText(event.target.value)} />
      </> : <>
        <p className="muted">{found.items.length === 0 ? 'Não achei nenhum fato nesse texto. Cole uma lista, com um fato por linha.'
          : `Marque o que os bots devem lembrar. ${found.room === 0 ? 'A memória está cheia: apague algo antes.' : `Cabem ${found.room} de uma vez.`}`}</p>
        <ul className="import-list">{found.items.map((item, index) => <li key={index}><label className={item.problem ? 'off' : ''}>
          <input type="checkbox" checked={chosen.includes(item.text)} disabled={!!item.problem || busy || (!chosen.includes(item.text) && chosen.length >= found.room)}
            onChange={event => setChosen(current => event.target.checked ? [...current, item.text] : current.filter(fact => fact !== item.text))} />
          <span>{item.text}{item.problem && <small>Fica de fora: {item.problem}.</small>}</span></label></li>)}</ul>
      </>}
      {error && <p className="feedback" role="alert">{error}</p>}
      <div className="bot-delete-actions">
        <button type="button" className="secondary" disabled={busy} onClick={() => found ? setFound(null) : close()}>Voltar</button>
        {found ? <button type="button" className="primary" disabled={busy || chosen.length === 0} onClick={() => void save()}>{busy ? 'Guardando…' : `Guardar ${chosen.length}`}</button>
          : <button type="button" className="primary" disabled={busy || !text.trim()} onClick={() => void read()}>{busy ? 'Lendo…' : 'Conferir'}</button>}
      </div>
    </Modal>}
  </>
}
