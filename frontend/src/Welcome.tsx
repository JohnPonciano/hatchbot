import { AgendaApps } from './AgendaApps'
import { ArrowLeft, ArrowRight, Check, Clock, Copy, Egg as EggIcon, MessageCircle, RefreshCw, Sparkles } from 'lucide-react'
import { useState } from 'react'
import type { ReactNode } from 'react'
import { errorMessage } from './api'
import type { Bot, User } from './api'
import { useBrowserStatus } from './BrowserPanel'
import { companyApi } from './companyApi'
import type { CompanyProfile, Sells, TeamSuggestion } from './companyApi'
import { CompanyFields, CompanyName, CompanySummary, SellsField, caring, companyReady, emptyCompany } from './CompanyCard'
import { Creature } from './Egg'
import { ConnectApps } from './Hatch'

type Step = 'source' | 'card' | 'team' | 'reply' | 'connect'
const titles: Record<Step, string> = {
  source: 'Empresa', card: 'Ficha', team: 'Equipe', reply: 'Primeira resposta', connect: 'Conectar',
}
const MORNING = 'Abra o WhatsApp e me diga quem está esperando resposta e o que cada pessoa quer. '
  + 'Rascunhe as respostas com a ficha da empresa. Não envie nada.'

const ownWords: Record<Sells, string> = {
  '': 'O que vocês fazem e para quem.\nPreços, um por linha\nDias e horários',
  products: 'Vendemos roupas femininas pelo WhatsApp.\nVestido midi R$ 159\nEntrega no centro R$ 12\nSeg a sáb, 9h às 18h',
  services: 'Instalamos e limpamos ar-condicionado.\nLimpeza de split R$ 180\nInstalação sob orçamento\nSeg a sex, 8h às 18h',
  both: 'Temos um pet shop com banho e tosa.\nBanho R$ 60\nRação 10 kg R$ 149\nSeg a sáb, 9h às 18h',
}
const careWords = 'Somos uma clínica de psicologia no centro, presencial e online.\nSessão de 50 minutos R$ 200\nSeg a sex, 9h às 18h'
const customerAsks: Record<Sells, string> = {
  '': 'Oi! Quanto custa e tem horário amanhã?',
  products: 'Oi! Tem no tamanho M? Quanto fica com a entrega?',
  services: 'Oi! Quanto fica o serviço e quando vocês conseguem vir?',
  both: 'Oi! Quanto custa e tem horário amanhã?',
}

/** O cliente de teste pergunta por algo que a própria empresa vende. */
function customerAsk(card: CompanyProfile) {
  const item = card.services.split('\n').find(line => line.includes('R$'))?.split(/\s*(?:—|–|-|:|R\$)\s*/)[0].trim().toLowerCase()
  if (!item || item.length > 60) return customerAsks[card.sells]
  return `Oi! Queria saber o preço de ${item}. ${card.sells === 'products' ? 'Ainda tem?' : 'Tem horário esta semana?'}`
}

const skippedKey = (user: User) => `zaizai-boas-vindas:${user.id}`
export const welcomeSkipped = (user: User) => localStorage.getItem(skippedKey(user)) !== null

/** Primeiro acesso: a empresa se apresenta, a equipe nasce pronta e responde a um cliente de verdade. */
export function Welcome({ user, onTeam, onFinish, onSingle }: {
  user: User
  onTeam: (bots: Bot[]) => void
  onFinish: (bot: Bot | null) => void
  onSingle: () => void
}) {
  const [step, setStep] = useState<Step | null>(null)
  const [canEdit, setCanEdit] = useState(false)
  // Quem administra só sai daqui depois de dizer que empresa é.
  const [known, setKnown] = useState(user.role !== 'admin')
  const [site, setSite] = useState('')
  const [notes, setNotes] = useState('')
  const [card, setCard] = useState<CompanyProfile>(emptyCompany)
  const [team, setTeam] = useState<TeamSuggestion[]>([])
  const [bots, setBots] = useState<Bot[]>([])
  const [message, setMessage] = useState('')
  const [note, setNote] = useState('')
  const [draft, setDraft] = useState('')
  const [edited, setEdited] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [fixing, setFixing] = useState(false)
  const [copied, setCopied] = useState(false)
  const [visit] = useState(() => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`)

  const steps: Step[] = canEdit ? ['source', 'card', 'team', 'reply', 'connect'] : ['card', 'team', 'reply', 'connect']
  const index = step ? steps.indexOf(step) : -1
  const chosen = team.filter(item => item.picked)
  const lead = bots.find(bot => bot.focus === 'messages') ?? bots[0]

  function go(next: Step) {
    setError('')
    setStep(next)
  }

  async function run(label: string, action: () => Promise<void>) {
    setBusy(label)
    setError('')
    try {
      await action()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy('')
    }
  }

  function skip() {
    localStorage.setItem(skippedKey(user), '1')
    onFinish(null)
  }

  async function openTeam() {
    setTeam(await companyApi.team())
    go('team')
  }

  const start = () => run('start', async () => {
    const found = await companyApi.card()
    setCard(found.profile)
    setCanEdit(found.can_edit)
    if (found.filled) setKnown(true)
    go(found.filled || !found.can_edit ? 'card' : 'source')
  })

  const read = () => run('read', async () => {
    setCard({ ...await companyApi.draftCard(site.trim(), notes.trim(), card.sells), name: card.name.trim() })
    setFixing(false)
    go('card')
  })

  const saveCard = () => run('card', async () => {
    await companyApi.saveCard(card)
    setKnown(true)
    await openTeam()
  })

  const createTeam = () => run('team', async () => {
    const created = await companyApi.createTeam(chosen.map(item => item.bot), [visit, ...chosen.map(item => item.bot.name)].join(':'))
    setBots(created)
    onTeam(created)
    // A primeira resposta já chega pronta: a pessoa vê o trabalho antes de conectar qualquer conta.
    const ask = customerAsk(card)
    setMessage(ask)
    go('reply')
    setBusy('reply')
    const first = created.find(bot => bot.focus === 'messages') ?? created[0]
    setDraft((await companyApi.firstReply(first.id, ask, '')).draft)
  })

  const answer = () => run('reply', async () => {
    setDraft((await companyApi.firstReply(lead.id, message.trim(), note.trim())).draft)
    setEdited(false)
    setCopied(false)
  })

  const keep = () => run('keep', async () => {
    await companyApi.keepReply(lead.id, message.trim(), draft.trim(), edited)
    go('connect')
  })

  async function copy() {
    try {
      await navigator.clipboard.writeText(draft)
      setCopied(true)
    } catch {
      setError('Selecione o texto e copie manualmente.')
    }
  }

  const previous = step === 'card' && canEdit ? 'source' : step === 'team' ? 'card' : null
  return <div className="hatch-shell">
    <header className="hatch-top">
      {previous ? <button className="icon-button" onClick={() => go(previous)} disabled={!!busy} aria-label="Voltar"><ArrowLeft size={18} /></button> : <span />}
      {step ? <ol className="hatch-progress" aria-label={`Etapa ${index + 1} de ${steps.length}: ${titles[step]}`}>
        {steps.map((item, position) => <li key={item} className={position <= index ? 'done' : ''} />)}
      </ol> : <span />}
      {bots.length === 0 && known ? <button className="text-button" onClick={skip} disabled={!!busy}>Pular por agora</button> : <span />}
    </header>
    <div className="welcome-body">
      {error && <p className="feedback" role="alert">{error}</p>}
      <div className="hatch-panel" key={step ?? 'intro'}>
        {step === null && <>
          <span className="hatch-kicker"><Sparkles size={14} /> Bem-vindo</span>
          <h1>{user.name}, vamos montar a sua equipe.</h1>
          <p>{user.role === 'admin'
            ? 'Conte o que a empresa faz, receba os bots certos para ela e veja um deles responder a um cliente. Leva poucos minutos.'
            : `Você entrou em ${user.company}. Confira os dados da empresa, receba os bots certos para ela e veja um deles responder a um cliente.`}</p>
          <div className="hatch-actions">
            <button className="primary" disabled={!!busy} onClick={() => void start()}>{busy ? 'Abrindo…' : 'Começar'} <ArrowRight size={16} /></button>
          </div>
        </>}

        {step === 'source' && <form onSubmit={event => { event.preventDefault(); void read() }}>
          <h1>O que a sua empresa faz?</h1>
          <p>Cole o site e a ZaiZai preenche a ficha. Não tem site? Escreva do seu jeito, ou cole a tabela de preços.</p>
          <CompanyName value={card.name} onChange={name => setCard({ ...card, name })} />
          <SellsField value={card.sells} onChange={sells => setCard({ ...card, sells })} />
          <label className="hatch-label"><span>Site <small>opcional</small></span>
            <input className="hatch-input" inputMode="url" autoCapitalize="none" placeholder="suaempresa.com.br" maxLength={2000}
              value={site} onChange={event => setSite(event.target.value)} /></label>
          <label className="hatch-label"><span>Com as suas palavras <small>opcional, se colou o site</small></span>
            <textarea rows={5} maxLength={8000} value={notes} onChange={event => setNotes(event.target.value)}
              placeholder={card.sells !== 'products' && caring(card) ? careWords : ownWords[card.sells]} /></label>
          <div className="hatch-actions">
            <button className="primary" disabled={!!busy || !card.name.trim() || !(site.trim() || notes.trim())}>{busy ? 'Lendo…' : 'Preencher ficha'} <ArrowRight size={16} /></button>
            <button type="button" className="text-button" disabled={!!busy || !card.name.trim()} onClick={() => { setFixing(true); go('card') }}>Preencher à mão</button>
          </div>
        </form>}

        {step === 'card' && !canEdit && <>
          <h1>Você está em {user.company}.</h1>
          <p>Os bots vão falar em nome desta empresa, com os dados abaixo. A sua empresa é outra? Pare aqui e peça um cadastro próprio a quem te convidou.</p>
          {card.about.trim() || card.services.trim() || card.segment.trim() ? <CompanySummary value={card} />
            : <p className="company-missing" role="status">Esta empresa ainda não preencheu a ficha. Peça a quem administra: sem ela, os bots param e perguntam para você.</p>}
          <div className="hatch-actions">
            <button className="primary" disabled={!!busy} onClick={() => void run('card', openTeam)}>{busy ? 'Abrindo…' : 'É esta empresa'} <ArrowRight size={16} /></button>
          </div>
        </>}

        {step === 'card' && canEdit && !fixing && companyReady(card) && <>
          <h1>Entendi certo?</h1>
          <p>É assim que os bots vão falar de {card.name} com os clientes.</p>
          <CompanySummary value={card} />
          <div className="hatch-actions">
            <button className="primary" disabled={!!busy} onClick={() => void saveCard()}>{busy ? 'Salvando…' : 'Está certo'} <ArrowRight size={16} /></button>
            <button type="button" className="secondary" disabled={!!busy} onClick={() => setFixing(true)}>Corrigir ou completar</button>
          </div>
        </>}

        {step === 'card' && canEdit && (fixing || !companyReady(card)) && <form onSubmit={event => { event.preventDefault(); void saveCard() }}>
          <h1>Confira a ficha da empresa.</h1>
          <p>Os bots respondem aos clientes com isto. Corrija o que estiver errado e complete o que souber: o resto pode ficar para depois.</p>
          <CompanyFields required value={card} onChange={setCard} />
          <div className="hatch-actions">
            <button className="primary" disabled={!!busy}>{busy ? 'Salvando…' : 'Está certo'} <ArrowRight size={16} /></button>
          </div>
        </form>}

        {step === 'team' && <>
          <h1>Esta é a sua equipe.</h1>
          <p>Eles usam a ficha de {card.name || user.company} e pedem o seu OK antes de enviar qualquer coisa. Dá para mudar tudo depois.</p>
          <div className="welcome-team" role="group" aria-label="Bots da equipe">
            {team.map(item => <button key={item.bot.name} type="button" className="hatch-option" aria-pressed={item.picked}
              onClick={() => setTeam(team.map(other => other === item ? { ...item, picked: !item.picked } : other))}>
              <Creature shape={item.bot.shape} color={item.bot.color} size={46} />
              <span className="welcome-member"><strong>{item.bot.name} <small>{item.role}</small></strong><span>{item.why}</span></span>
              <span className="welcome-check" aria-hidden="true">{item.picked && <Check size={14} />}</span>
            </button>)}
          </div>
          <div className="hatch-actions">
            <button className="primary" disabled={!!busy || chosen.length === 0} onClick={() => void createTeam()}>
              {busy ? 'Criando…' : chosen.length === 1 ? 'Criar 1 bot' : `Criar ${chosen.length} bots`} <ArrowRight size={16} /></button>
            <button className="text-button" disabled={!!busy} onClick={onSingle}><EggIcon size={15} /> Criar um bot do zero</button>
          </div>
        </>}

        {step === 'reply' && lead && <form onSubmit={event => { event.preventDefault(); void answer() }}>
          <h1>Chegou um cliente de teste.</h1>
          <p>{lead.name} já responde com os dados da sua empresa. Aprove, corrija ou troque pela mensagem de um cliente de verdade. Nada é enviado.</p>
          <label className="hatch-label">Mensagem do cliente
            <textarea rows={3} maxLength={2000} required readOnly={!!busy} value={message} placeholder={customerAsks[card.sells]}
              onChange={event => { setMessage(event.target.value); setDraft('') }} /></label>
          {busy === 'reply' && !draft && <p className="loading" role="status">{lead.name} está escrevendo…</p>}
          {draft && <>
            <label className="hatch-label"><span>Resposta de {lead.name} <small>pode editar</small></span>
              <textarea className="welcome-draft" rows={5} maxLength={2000} value={draft} onChange={event => { setDraft(event.target.value); setEdited(true); setCopied(false) }} /></label>
            <label className="hatch-label"><span>Quer mudar algo? <small>opcional</small></span>
              <input value={note} maxLength={500} placeholder="Ex.: mais curta e direta" onChange={event => setNote(event.target.value)} /></label>
          </>}
          <div className="hatch-actions">
            {draft ? <>
              <button type="button" className="primary" disabled={!!busy || !draft.trim()} onClick={() => void keep()}><Check size={16} /> Aprovar</button>
              <button type="button" className="secondary" disabled={!!busy} onClick={() => void copy()}><Copy size={15} /> {copied ? 'Copiado' : 'Copiar'}</button>
              <button className="secondary" disabled={!!busy}><RefreshCw size={15} /> {busy === 'reply' ? 'Escrevendo…' : 'Refazer'}</button>
            </> : <button className="primary" disabled={!!busy || !message.trim()}>{busy ? 'Escrevendo…' : 'Ver resposta'} <ArrowRight size={16} /></button>}
            {!draft && <button type="button" className="text-button" disabled={!!busy} onClick={() => go('connect')}>Pular</button>}
          </div>
        </form>}

        {step === 'connect' && lead && <Connect bot={lead} shop={card.sells !== 'services'} agenda={card.sells !== 'products'} busy={!!busy} run={run} finish={() => onFinish(lead)} />}
      </div>
    </div>
  </div>
}

function Connect({ bot, shop, agenda, busy, run, finish }: {
  bot: Bot; shop: boolean; agenda: boolean; busy: boolean; run: (label: string, action: () => Promise<void>) => Promise<void>; finish: () => void
}): ReactNode {
  const { status } = useBrowserStatus(bot.id)
  const [daily, setDaily] = useState(false)
  return <>
    <h1>Agora conecte o WhatsApp.</h1>
    <p>Cada bot tem o próprio navegador. Entre uma vez no WhatsApp e {bot.name} passa a ler as mensagens que chegam. Dá para fazer isso depois.</p>
    <ConnectApps bot={bot} shop={shop} />
    {agenda && <AgendaApps beforeLeaving={async () => {
      // O login sai desta página: a rotina marcada não pode se perder.
      if (daily) await companyApi.dailyRoutine(bot.id, MORNING)
      setDaily(false)
    }} />}
    {status?.available && <label className="welcome-routine">
      <input type="checkbox" checked={daily} onChange={event => setDaily(event.target.checked)} />
      <span><strong><Clock size={14} /> Todo dia às 8h, me diga quem espera resposta</strong>
        <small>Precisa do WhatsApp conectado. {bot.name} lê e rascunha, mas não envia.</small></span>
    </label>}
    <div className="hatch-actions">
      <button className="primary" disabled={busy} onClick={() => void run('finish', async () => {
        if (daily) await companyApi.dailyRoutine(bot.id, MORNING)
        finish()
      })}><MessageCircle size={16} /> Conversar com {bot.name}</button>
      <button type="button" className="text-button" disabled={busy} onClick={finish}>Conectar depois</button>
    </div>
  </>
}
