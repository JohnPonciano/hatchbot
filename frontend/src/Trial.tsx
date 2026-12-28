import { AlertTriangle, Info, LogOut, RefreshCw } from 'lucide-react'
import type { User } from './api'
import { PlansPanel } from './Plans'
import type { TrialNotice } from './trialNotice'
import './trial.css'

export function TrialBanner({ notice, openPlan }: { notice: TrialNotice; openPlan: () => void }) {
  return <div className={`system-banner ${notice.urgent ? 'warning' : ''}`} role="status">
    {notice.urgent ? <AlertTriangle size={16} aria-hidden /> : <Info size={16} aria-hidden />}
    <span>{notice.text}</span>
    <button className="secondary" onClick={openPlan}>{notice.action}</button>
  </div>
}

/** Fim do teste, ou a pessoa quis pagar antes. Nada foi apagado, e dá para voltar a ler. */
export function PlanScreen({ user, back, logout }: { user: User; back: () => void; logout: () => void }) {
  const admin = user.role === 'admin'
  const ended = user.closed && user.plan_status === 'trial'
  return <main className="plan-screen wide">
    <h1>{ended ? 'Seu teste acabou.' : user.closed ? 'Seu plano está parado.' : 'Continue com a sua equipe.'}</h1>
    <p>{user.closed
      ? `Os bots de ${user.company} pararam, mas nada foi apagado. Conversas, ficha e equipe voltam como estavam quando o plano for ativado.`
      : `Ative o plano de ${user.company} e os bots continuam sem parar.`}</p>
    {!admin && <p className="plan-note">Quem administra a conta da empresa pode ativar o plano.</p>}
    <PlansPanel user={user} />
    <div className="plan-actions">
      <button className="secondary" onClick={() => window.location.reload()}><RefreshCw size={15} /> Atualizar</button>
      <button className="secondary" onClick={back}>{user.closed ? 'Ver minhas conversas' : 'Voltar'}</button>
      <button className="text-button" onClick={logout}><LogOut size={15} /> Sair</button>
    </div>
  </main>
}
