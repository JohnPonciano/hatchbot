import { ArrowLeft, ArrowRight, Check, Egg as EggIcon, Plus, UsersRound, X } from 'lucide-react'
import { useState } from 'react'
import type { User } from './api'
import { companyApi } from './companyApi'
import type { CompanyCard, TeamSuggestion } from './companyApi'
import { CompanyFields, CompanySummary, companyReady } from './CompanyCard'
import { Creature } from './Egg'
import { openSpace } from './openSpace'
import { SpacePeople, personOf, plural, useSpaces } from './Spaces'
import { spacesApi } from './spacesApi'

export type CreateStep = 'kind' | 'place' | 'company' | 'work' | 'team'
const steps = ['place', 'company', 'work', 'team'] as const
const titles = { place: 'Espaço', company: 'Empresa', work: 'Trabalho', team: 'Equipe' }
const ideas = [
  'Atender clientes no WhatsApp', 'Recuperar vendas paradas', 'Cuidar dos pedidos e das trocas',
  'Confirmar e remarcar horários', 'Acompanhar serviços em andamento', 'Organizar contas a pagar e a receber', 'Criar posts e campanhas',
]

/** O + da lateral: um bot, ou uma equipe em um espaço. Nada é criado antes do último passo. */
export function NewTeam({ user, start, onBot, onCancel, onCreated }: {
  user: User; start: CreateStep; onBot: () => void; onCancel: () => void; onCreated: () => Promise<void>
}) {
  const { data, busy, error, load, run } = useSpaces()
  const [step, setStep] = useState<CreateStep>(start)
  // Vazio: espaço novo.
  const [spaceId, setSpaceId] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [members, setMembers] = useState([personOf(user)])
  const [goal, setGoal] = useState('')
  const [company, setCompany] = useState<CompanyCard | null>(null)
  const [fixing, setFixing] = useState(false)
  const [team, setTeam] = useState<TeamSuggestion[]>([])
  const [visit] = useState(() => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`)
  // Abre já carregando os espaços, sem efeito.
  const [loader] = useState(() => (element: HTMLDivElement | null) => { if (element) void load() })

  const index = steps.findIndex(item => item === step)
  const places = data?.spaces.filter(space => space.member) ?? []
  const place = places.find(space => space.id === spaceId)
  const chosen = team.filter(item => item.picked)
  const back = () => index > 0 ? setStep(steps[index - 1]) : setStep('kind')

  // Os bots nascem do que a ficha diz: sem conferir antes, uma clínica recebia equipe de loja.
  const openCompany = () => run(async () => {
    const found = await companyApi.card()
    setCompany(found)
    setFixing(found.can_edit && !companyReady(found.profile))
    setStep('company')
  })

  const confirmCompany = () => run(async () => {
    if (company && fixing) {
      await companyApi.saveCard(company.profile)
      setFixing(false)
    }
    setStep('work')
  })

  const suggest = () => run(async () => {
    setTeam(await spacesApi.planTeam(goal.trim(), spaceId))
    setStep('team')
  })

  const create = () => run(async () => {
    const bots = chosen.map(item => item.bot)
    const where = place ? { space_id: place.id } : { space: { name: name.trim(), members } }
    // Mudou o lugar ou os bots depois de um erro: é outra equipe.
    const key = [visit, place?.id ?? name.trim(), ...bots.map(bot => bot.name)].join(':').slice(0, 300)
    const made = await spacesApi.createTeam({ goal: goal.trim(), bots, idempotency_key: key, ...where })
    openSpace.landing = { space: made.space_id, bot: made.bots[0].id }
    await onCreated()
  })

  return <div className="hatch-shell" ref={loader}>
    <header className="hatch-top">
      {step !== 'kind' ? <button className="icon-button" onClick={back} disabled={busy} aria-label="Voltar"><ArrowLeft size={18} /></button> : <span />}
      {step !== 'kind' ? <ol className="hatch-progress" aria-label={`Etapa ${index + 1} de ${steps.length}: ${titles[step]}`}>
        {steps.map((item, position) => <li key={item} className={position <= index ? 'done' : ''} />)}
      </ol> : <span />}
      <button className="text-button" onClick={onCancel} disabled={busy}><X size={16} /> Cancelar</button>
    </header>
    <div className="welcome-body">
      {error && <p className="feedback" role="alert">{error}</p>}
      <div className="hatch-panel" key={step}>
        {step === 'kind' && <>
          <h1>O que você quer criar?</h1>
          <div className="welcome-team">
            <button type="button" className="hatch-option" onClick={onBot}>
              <span className="space-icon"><EggIcon size={19} /></span>
              <span className="welcome-member"><strong>Um bot</strong><span>Você escolhe o nome, o trabalho e a aparência.</span></span><ArrowRight size={16} /></button>
            <button type="button" className="hatch-option" onClick={() => setStep('place')}>
              <span className="space-icon"><UsersRound size={19} /></span>
              <span className="welcome-member"><strong>Uma equipe</strong><span>Conte o trabalho e receba os bots prontos, em um espaço para usar com outras pessoas.</span></span><ArrowRight size={16} /></button>
          </div>
        </>}

        {step === 'place' && <form onSubmit={event => { event.preventDefault(); void openCompany() }}>
          <h1>Onde a equipe vai trabalhar?</h1>
          <p>Em um espaço, todos que participam usam os mesmos bots e veem as mesmas conversas.</p>
          {!data ? !error && <p role="status" className="muted">Carregando…</p> : <>
            {places.length > 0 && <div className="welcome-team" role="group" aria-label="Espaço da equipe">
              <button type="button" className="hatch-option" aria-pressed={!place} onClick={() => setSpaceId(null)}>
                <span className="space-icon"><Plus size={19} /></span>
                <span className="welcome-member"><strong>Espaço novo</strong><span>Você dá o nome e escolhe quem participa.</span></span>
                <span className="welcome-check" aria-hidden="true">{!place && <Check size={14} />}</span></button>
              {places.map(space => <button key={space.id} type="button" className="hatch-option" aria-pressed={space === place} onClick={() => setSpaceId(space.id)}>
                <span className="space-icon"><UsersRound size={19} /></span>
                <span className="welcome-member"><strong>{space.name}</strong><span>{plural(space.bots, 'bot', 'bots')} · {plural(space.members.length, 'pessoa', 'pessoas')}</span></span>
                <span className="welcome-check" aria-hidden="true">{space === place && <Check size={14} />}</span></button>)}
            </div>}
            {!place && <>
              <label className="hatch-label">Nome do espaço
                <input required maxLength={40} placeholder="Ex.: Atendimento da loja" value={name} onChange={event => setName(event.target.value)} /></label>
              <SpacePeople people={data.people} members={members} me={personOf(user)} locked onChange={setMembers} />
            </>}
            <div className="hatch-actions"><button className="primary" disabled={busy || (!place && !name.trim())}>Continuar <ArrowRight size={16} /></button></div>
          </>}
        </form>}

        {step === 'company' && company && <form onSubmit={event => { event.preventDefault(); void confirmCompany() }}>
          <h1>{fixing ? 'Conte sobre a empresa.' : `A equipe vai atender por ${company.profile.name}.`}</h1>
          <p>{fixing ? 'É daqui que saem os bots certos e o que eles respondem. Loja e clínica, por exemplo, recebem equipes diferentes.'
            : 'Confira se está certo: os bots são escolhidos e respondem com estes dados.'}</p>
          {fixing ? <CompanyFields required value={company.profile} onChange={profile => setCompany({ ...company, profile })} /> : <CompanySummary value={company.profile} />}
          {!company.can_edit && !companyReady(company.profile) && <p className="company-missing" role="status">
            A ficha está incompleta. Peça a quem administra para preencher: sem ela, a equipe pode vir errada.</p>}
          <div className="hatch-actions">
            <button className="primary" disabled={busy}>{busy ? 'Salvando…' : 'Está certo'} <ArrowRight size={16} /></button>
            {company.can_edit && !fixing && <button type="button" className="secondary" onClick={() => setFixing(true)}>Corrigir</button>}
          </div>
        </form>}

        {step === 'work' && <form onSubmit={event => { event.preventDefault(); void suggest() }}>
          <h1>O que a equipe vai fazer?</h1>
          <p>Escreva do seu jeito. Quanto mais claro o trabalho, mais certos os bots.</p>
          <label className="hatch-label">Trabalho da equipe
            <textarea rows={5} required minLength={3} maxLength={1500} autoFocus value={goal} onChange={event => setGoal(event.target.value)}
              placeholder="Ex.: responder clientes no WhatsApp, cobrar quem não pagou e me mandar um resumo no fim do dia" /></label>
          <div className="settings-pills team-ideas" role="group" aria-label="Ideias de trabalho">
            {ideas.map(idea => <button key={idea} type="button" className="secondary" disabled={goal.includes(idea)}
              onClick={() => setGoal(current => [current.trim(), idea].filter(Boolean).join('\n').slice(0, 1500))}><Plus size={13} /> {idea}</button>)}
          </div>
          <div className="hatch-actions"><button className="primary" disabled={busy || goal.trim().length < 3}>{busy ? 'Montando a equipe…' : 'Montar equipe'} <ArrowRight size={16} /></button></div>
        </form>}

        {step === 'team' && <>
          <h1>Esta é a sua equipe.</h1>
          <p>Ela vai para o espaço <strong>{place?.name ?? name.trim()}</strong>. Toque para tirar quem não precisar. Eles pedem o seu OK antes de enviar qualquer coisa, e dá para mudar tudo depois.</p>
          <div className="welcome-team" role="group" aria-label="Bots da equipe">
            {team.map(item => <button key={item.bot.name} type="button" className="hatch-option" aria-pressed={item.picked}
              onClick={() => setTeam(team.map(other => other === item ? { ...item, picked: !item.picked } : other))}>
              <Creature shape={item.bot.shape} color={item.bot.color} size={46} />
              <span className="welcome-member"><strong>{item.bot.name} <small>{item.role}</small></strong><span>{item.why}</span></span>
              <span className="welcome-check" aria-hidden="true">{item.picked && <Check size={14} />}</span>
            </button>)}
          </div>
          <div className="hatch-actions">
            <button className="primary" disabled={busy || chosen.length === 0} onClick={() => void create()}>
              {busy ? 'Criando…' : `Criar ${plural(chosen.length, 'bot', 'bots')}`} <ArrowRight size={16} /></button>
          </div>
        </>}
      </div>
    </div>
  </div>
}
