import { useEffect, useState } from 'react'
import { api, errorMessage } from './api'

let registration: Promise<ServiceWorkerRegistration | undefined> | undefined

export function registerApp() {
  if (!import.meta.env.PROD || !window.isSecureContext || !('serviceWorker' in navigator)) return
  registration ??= navigator.serviceWorker.register('/sw.js').catch(error => {
    console.warn('Falha ao registrar o ZaiZai como PWA.', error)
    return undefined
  })
}

export async function browserSubscription() {
  const worker = await registration
  return worker && 'pushManager' in worker ? worker.pushManager.getSubscription() : null
}

export function PushSettings() {
  const [config, setConfig] = useState<{ public_key: string | null; active: boolean }>()
  const [worker, setWorker] = useState<ServiceWorkerRegistration>()
  const [permission, setPermission] = useState<NotificationPermission>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const [supported, setSupported] = useState<boolean>()

  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      const worker = await registration
      if (controller.signal.aborted) return
      if (!worker || !('pushManager' in worker) || !('Notification' in window)) {
        setSupported(false)
        return
      }
      const activeWorker = await navigator.serviceWorker.ready
      if (controller.signal.aborted) return
      setSupported(true)
      setWorker(activeWorker)
      setPermission(Notification.permission)
      const subscription = await activeWorker.pushManager.getSubscription()
      const next = await api.pushStatus(subscription?.endpoint, controller.signal)
      if (!controller.signal.aborted) setConfig(next)
    }
    void load().catch(error => { if (!controller.signal.aborted) setError(errorMessage(error)) })
    return () => controller.abort()
  }, [retry])

  async function toggle() {
    if (!config?.public_key || !worker || busy) return
    setBusy(true)
    setError('')
    try {
      if (config.active) {
        const subscription = await worker.pushManager.getSubscription()
        if (subscription) {
          await api.unsubscribePush(subscription.endpoint)
          setConfig({ ...config, active: false })
          await subscription.unsubscribe()
        } else {
          setConfig({ ...config, active: false })
        }
      } else {
        const granted = await Notification.requestPermission()
        setPermission(granted)
        if (granted !== 'granted') return
        const key = Uint8Array.from(atob(config.public_key.replace(/-/g, '+').replace(/_/g, '/')), char => char.charCodeAt(0))
        let subscription = await worker.pushManager.getSubscription()
        if (subscription) {
          const bound = subscription.options.applicationServerKey
          if (bound && new Uint8Array(bound).some((byte, index) => byte !== key[index])) {
            await api.unsubscribePush(subscription.endpoint)
            await subscription.unsubscribe()
            subscription = null
          }
        }
        subscription ??= await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key })
        const keys = subscription.toJSON().keys
        if (!keys?.p256dh || !keys.auth) throw new Error('O navegador não forneceu as chaves Web Push.')
        await api.subscribePush(subscription.endpoint, { p256dh: keys.p256dh, auth: keys.auth })
        setConfig({ ...config, active: true })
      }
    } catch (error) {
      setError(error instanceof DOMException
        ? 'O navegador não conseguiu alterar a inscrição de push. Confira a permissão e tente de novo.'
        : errorMessage(error))
    } finally {
      setBusy(false)
    }
  }

  return <section className="push-settings" aria-label="Notificações push">
    <div>
      <h2>Notificações push</h2>
      <p>{supported === false
        ? 'Use um navegador compatível em HTTPS. No iPhone ou iPad, adicione o ZaiZai à Tela de Início e abra por ela.'
        : config?.public_key === null
          ? 'As notificações push estão desativadas no servidor.'
          : permission === 'denied'
            ? 'Permita notificações para o ZaiZai nas configurações do navegador ou do dispositivo.'
            : 'Receba avisos de respostas e checagens neste dispositivo.'}</p>
    </div>
    {error && <p role="alert">{error}</p>}
    {config?.public_key && (permission !== 'denied' || config.active) &&
      <button className="secondary" disabled={busy} onClick={() => void toggle()}>
        {busy ? 'Salvando…' : config.active ? 'Desativar neste dispositivo' : 'Ativar neste dispositivo'}
      </button>}
    {!config && error && <button className="secondary" onClick={() => { setError(''); setRetry(value => value + 1) }}>Tentar novamente</button>}
  </section>
}
