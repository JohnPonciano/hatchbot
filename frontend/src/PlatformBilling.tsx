import { useState } from 'react'
import { request } from './api'
import type { PlanStatus, PlatformCompanyDetail } from './api'
import { billingLabel } from './PlatformShared'
import type { Run } from './PlatformShared'
import './trial.css'

const options: Record<PlanStatus, string> = {
  trial: 'Em teste', active: 'Ativa (pagou)', past_due: 'Pagamento atrasado (só avisa)', cancelled: 'Cancelada (modo leitura)',
}

/** Dia local da pessoa, no formato do campo de data. */
function dayField(value: Date) {
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`
}

export function CompanyBilling({ company, run }: { company: PlatformCompanyDetail; run: Run }) {
  const [status, setStatus] = useState(company.plan_status)
  const [link, setLink] = useState(company.payment_link)
  const [until, setUntil] = useState(() => dayField(company.trial_ends_at ? new Date(company.trial_ends_at) : new Date(Date.now() + 14 * 86400000)))
  return <section className="platform-drawer-section">
    <h3>Teste e pagamento</h3>
    <p className="muted">Agora: {billingLabel(company)}.</p>
    <form className="platform-billing" onSubmit={event => {
      event.preventDefault()
      // O teste vale até o fim do dia escolhido.
      const end = status === 'trial' ? new Date(`${until}T23:59:59`).toISOString() : null
      void run(() => request(`/platform/companies/${company.id}/billing`, {
        method: 'POST', body: { status, trial_ends_at: end, payment_link: link.trim() },
      }), `Teste e pagamento de ${company.name} atualizados.`)
    }}>
      <div className="platform-billing-row">
        <label>Situação<select value={status} onChange={event => setStatus(event.target.value as PlanStatus)}>
          {Object.entries(options).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></label>
        {status === 'trial' && <label>Teste até<input type="date" required value={until} onChange={event => setUntil(event.target.value)} /></label>}
      </div>
      <label>Link de pagamento ou Pix copia e cola
        <textarea rows={2} maxLength={1000} value={link} placeholder="https://… ou o código Pix" onChange={event => setLink(event.target.value)} />
        <small className="muted">Aparece na tela de pagamento de quem administra a empresa.</small></label>
      <button className="secondary small">Salvar teste e pagamento</button>
    </form>
  </section>
}
