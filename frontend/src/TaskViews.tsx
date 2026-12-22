import { Bell, CalendarClock, Check, ListChecks, Pause, Play, Repeat, Trash2 } from 'lucide-react'
import type { ReactNode } from 'react'
import type { Bot, Followup, Notice, Routine, RoutineAction, RoutineGoalInput, Task } from './api'
import { intervals } from './Cards'
import { checkTargetLabel } from './catalog'
import { PushSettings } from './PushSettings'
import { RoutineForm, scheduleLabel } from './Routines'

const dateFormat = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'medium' })
const formatDate = (value: string) => dateFormat.format(new Date(value))

function Empty({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return <div className="empty-state"><span className="empty-icon">{icon}</span><h2>{title}</h2><p>{children}</p></div>
}

const statuses = { pending: 'Pendente', completed: 'Concluída', failed: 'Falhou', cancelled: 'Cancelada' }

const routineTitles: Record<RoutineAction, string> = {
  check_campaign_failures: 'Disparos que falharam',
  check_missing_leads: 'Leads fora do CRM',
  check_computer: 'Conferência do computador',
  run_goal: 'Rotina do bot',
}

function every(minutes: number) {
  return intervals.find(option => option.minutes === minutes)?.label ?? `A cada ${minutes} min`
}

export function routineTitle(routine: Routine) {
  if (routine.action === 'run_goal') return routine.goal
  if (routine.action === 'check_computer') return `Conferir ${checkTargetLabel(routine.target)} no computador`
  return routineTitles[routine.action]
}

export function TasksView({ tasks, ready, busy, cancel, followups, routines, toggle, bots, createRoutine, runRoutine, deleteRoutine }: {
  tasks: Task[]; ready: boolean; busy: string; cancel: (id: string) => void;
  followups: Followup[]; routines: Routine[]; toggle: (id: string, active: boolean) => void;
  bots: Bot[]; createRoutine: (input: RoutineGoalInput) => Promise<void>;
  runRoutine: (id: string) => void; deleteRoutine: (routine: Routine) => void;
}) {
  return <div className="list-page">
    <h1>Tarefas</h1><p className="page-intro">O que seus bots fizeram depois do seu OK, as rotinas e as checagens agendadas.</p>
    <h2 className="section-title">Criadas no CRM</h2>
    {followups.length === 0 ? <p className="muted section-empty">Nenhuma ainda. Aprove um card de tarefas no chat.</p>
      : <ul className="item-list">{followups.map(item => <li key={item.id} className="list-item">
        <span className="item-icon"><Check size={19} /></span>
        <div className="item-body"><h2>{item.title}</h2><p>{item.lead_name} · {item.lead_id}{item.bot_name ? ` · preparada por ${item.bot_name}` : ''} · {formatDate(item.created_at)}</p></div>
      </li>)}</ul>}
    <h2 className="section-title">Rotinas</h2>
    <p className="muted section-empty">Trabalhos que os bots repetem sozinhos, mesmo com o app fechado: notícias, pesquisas, resumos. Peça no chat do bot (“me manda as notícias de IA todo dia às 8h”) ou crie aqui.</p>
    <RoutineForm bots={bots} onCreate={createRoutine} />
    {routines.length === 0 ? <p className="muted section-empty">Nenhuma rotina ainda.</p>
      : <ul className="item-list">{routines.map(routine => <li key={routine.id} className="list-item">
        <span className="item-icon"><Repeat size={19} /></span>
        <div className="item-body">
          <h2>{routineTitle(routine)}{routine.bot_name ? ` · ${routine.bot_name}` : ''}</h2>
          <p>{routine.action === 'run_goal' ? scheduleLabel(routine.interval_minutes, routine.at) : every(routine.interval_minutes)} · {routine.active ? `próxima ${formatDate(routine.next_run_at)}` : 'pausada'}{routine.last_run_at ? ` · última ${formatDate(routine.last_run_at)}` : ''}</p>
          {routine.last_error && <p className="task-error">{routine.last_error}</p>}
        </div>
        <div className="item-actions routine-actions">
          {routine.action === 'run_goal' && <button className="secondary" disabled={!!busy} onClick={() => runRoutine(routine.id)}>
            <Play size={14} /> Rodar agora
          </button>}
          <button className="secondary" disabled={!!busy} onClick={() => toggle(routine.id, !routine.active)}>
            {routine.active ? <><Pause size={14} /> Pausar</> : <><Play size={14} /> Retomar</>}
          </button>
          <button className="text-button danger-text" disabled={!!busy} aria-label="Apagar rotina" title="Apagar rotina" onClick={() => deleteRoutine(routine)}>
            <Trash2 size={14} />
          </button>
        </div>
      </li>)}</ul>}
    <h2 className="section-title">Checagens agendadas</h2>
    {!ready ? <p className="loading">Carregando tarefas…</p> : tasks.length === 0
      ? <Empty icon={<ListChecks size={23} />} title="Nenhuma tarefa ainda">Peça uma nova checagem na conversa e confirme o agendamento.</Empty>
      : <ul className="item-list">{tasks.map(task => <li key={task.id} className="list-item">
        <span className="item-icon"><CalendarClock size={20} /></span>
        <div className="item-body">
          <h2>Rechecar leads do CRM</h2>
          <p>{task.status === 'pending' ? 'Próxima execução' : 'Horário agendado'} · {formatDate(task.run_at)}</p>
          {task.finished_at && <p>Execução finalizada · {formatDate(task.finished_at)}</p>}
          {task.missing_count !== null && <p>{task.missing_count === 0 ? 'Sem pendências. Nenhum aviso enviado.' : `Leads pendentes · ${task.missing_count}`}</p>}
          {task.error && <p className="task-error">{task.error}</p>}
        </div>
        <div className="item-actions"><span className={`status ${task.status}`}>{statuses[task.status]}</span>
          {task.status === 'pending' && <button className="secondary" disabled={!!busy} onClick={() => cancel(task.id)}>{busy === task.id ? 'Cancelando…' : 'Cancelar tarefa'}</button>}
        </div>
      </li>)}</ul>}
  </div>
}

export function NoticesView({ notices, ready, busy, read }: {
  notices: Notice[]; ready: boolean; busy: string; read: (id: string) => void;
}) {
  return <div className="list-page">
    <h1>Notificações</h1><p className="page-intro">Aqui aparecem os avisos de checagens agendadas.</p>
    <PushSettings />
    {!ready ? <p className="loading">Carregando notificações…</p> : notices.length === 0
      ? <Empty icon={<Bell size={23} />} title="Tudo em dia">Quando uma tarefa encontrar leads pendentes, o ZaiZai avisa você aqui.</Empty>
      : <ul className="item-list">{notices.map(notice => <li key={notice.id} className={`list-item ${notice.read_at ? '' : 'unread'}`}>
        <span className="item-icon"><Bell size={19} /></span>
        <div className="item-body"><h2>Checagem de leads</h2><p><time dateTime={notice.created_at}>{formatDate(notice.created_at)}</time></p><p className="notice-content">{notice.content}</p></div>
        {!notice.read_at && <button className="secondary" disabled={!!busy} onClick={() => read(notice.id)}>{busy === notice.id ? 'Salvando…' : 'Marcar como lida'}</button>}
      </li>)}</ul>}
  </div>
}
