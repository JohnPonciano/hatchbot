import { AlertTriangle, Info, LogOut, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api } from './api'
import type { Announcement, User } from './api'
import { TrialBanner } from './Trial'
import { trialNotice } from './trialNotice'

const DISMISSED = 'zaizai-dismissed-announcements'

function dismissed(): string[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(DISMISSED) ?? '[]')
    return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : []
  } catch {
    return []
  }
}

/** Faixas no topo: "entrando como" do suporte e avisos publicados pela Plataforma. */
export function SystemBanners({ user, openPlan }: { user: User; openPlan: () => void }) {
  const [items, setItems] = useState<Announcement[]>([])
  const [hidden, setHidden] = useState(dismissed)
  const [leaving, setLeaving] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    const load = () => api.announcements(controller.signal).then(setItems).catch(() => undefined)
    void load()
    const timer = window.setInterval(() => void load(), 5 * 60 * 1000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [])

  const shown = items.filter(item => !hidden.includes(item.id))
  const notice = trialNotice(user)
  if (!notice && !user.impersonated_by && !user.company_access && shown.length === 0) return null

  return <div className="system-banners">
    {user.impersonated_by && <div className="system-banner impersonating" role="status">
      <span>Você ({user.impersonated_by}) está vendo o ZaiZai como <strong>{user.name}</strong>, de {user.company}. Tudo que fizer aqui conta como essa pessoa.</span>
      <button className="secondary" disabled={leaving} onClick={() => {
        setLeaving(true)
        void api.endImpersonation().finally(() => window.location.assign('/'))
      }}><LogOut size={15} /> Voltar para minha conta</button>
    </div>}
    {user.company_access && <div className="system-banner impersonating" role="status">
      <span>Você está acessando a empresa <strong>{user.company}</strong> como super admin. Isso fica registrado.</span>
      <button className="secondary" disabled={leaving} onClick={() => {
        setLeaving(true)
        void api.endCompanyAccess().finally(() => window.location.assign('/'))
      }}><LogOut size={15} /> Voltar para minha empresa</button>
    </div>}
    {notice && <TrialBanner notice={notice} openPlan={openPlan} />}
    {shown.map(item => <div key={item.id} className={`system-banner ${item.level}`} role={item.level === 'warning' ? 'alert' : 'status'}>
      {item.level === 'warning' ? <AlertTriangle size={16} aria-hidden /> : <Info size={16} aria-hidden />}
      <span>{item.message}</span>
      <button className="icon-button" aria-label="Dispensar aviso" onClick={() => {
        const next = [...hidden, item.id].slice(-50)
        localStorage.setItem(DISMISSED, JSON.stringify(next))
        setHidden(next)
      }}><X size={16} /></button>
    </div>)}
  </div>
}
