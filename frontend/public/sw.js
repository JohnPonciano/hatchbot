const cacheName = 'dot-offline-v1'
const offlineAssets = ['/offline.html', '/offline.css', '/icons/dot-192.png']
const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i

self.addEventListener('install', event => {
  event.waitUntil(caches.open(cacheName).then(cache => cache.addAll(offlineAssets)).then(() => self.skipWaiting()))
})

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) {
      if (key.startsWith('dot-offline-') && key !== cacheName) await caches.delete(key)
    }
    await self.clients.claim()
  })())
})

self.addEventListener('fetch', event => {
  const url = new URL(event.request.url)
  if (url.origin !== self.location.origin || event.request.method !== 'GET') return
  if (offlineAssets.includes(url.pathname)) {
    event.respondWith(fetch(event.request).catch(() => caches.open(cacheName).then(cache => cache.match(url.pathname))))
  } else if (event.request.mode === 'navigate' && url.pathname === '/') {
    // Only the public offline screen is cached. Chat, sessions and other API data always go to the server.
    event.respondWith(fetch(event.request).catch(() => caches.open(cacheName).then(cache => cache.match('/offline.html'))))
  }
})

self.addEventListener('push', event => {
  let data
  try { data = event.data?.json() } catch { return }
  if (!['message', 'notice', 'alert', 'approval'].includes(data?.kind)) return
  const bot = typeof data.bot === 'string' && uuid.test(data.bot) ? data.bot : 'principal'
  const notice = data.kind === 'notice'
  const alert = data.kind === 'alert'
  const approval = data.kind === 'approval'
  const item = typeof data.item === 'string' && uuid.test(data.item) ? data.item : ''
  const alertId = typeof data.event === 'string' && /^\d{1,19}$/.test(data.event) ? data.event : null
  // O payload vai cifrado com as chaves da assinatura: título, prévia e ícone do agente
  // viajam nele e só o aparelho da pessoa consegue ler.
  const title = typeof data.title === 'string' && data.title.trim()
    ? (alert ? data.title.trim() + ': urgente' : data.title.trim())
    : (alert ? 'ZaiZai: urgente' : 'ZaiZai')
  const body = typeof data.body === 'string' && data.body.trim()
    ? data.body.trim().slice(0, 180)
    : alert ? 'O agente encontrou algo urgente. Toque para ver os detalhes.'
      : notice ? 'Você tem um novo aviso de checagem.' : 'Você recebeu uma resposta.'
  const icon = typeof data.icon === 'string' && /^\/api\/bots\/[0-9a-f-]{36}\/icon\.png$/i.test(data.icon)
    ? data.icon : '/icons/dot-192.png'
  event.waitUntil(self.registration.showNotification(title, {
    body,
    icon,
    badge: '/icons/dot-192.png',
    tag: approval ? 'dot-approval-' + item : alert ? 'dot-alert-' + bot + '-' + (alertId ?? Date.now()) : notice ? 'dot-notices' : 'dot-chat-' + bot,
    requireInteraction: alert,
    renotify: alert && !alertId,
    vibrate: alert ? [200, 100, 200, 100, 400] : undefined,
    data: { url: approval ? '/?page=approvals' + (item && '&item=' + item) : notice ? '/?page=notifications' : '/?bot=' + bot },
  }))
})

self.addEventListener('notificationclick', event => {
  const target = new URL(event.notification.data.url, self.location.origin)
  event.notification.close()
  if (target.origin !== self.location.origin || target.pathname !== '/') return
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
    const app = windows.find(client => {
      const url = new URL(client.url)
      return url.origin === target.origin && url.pathname === '/' && !url.hash
    })
    if (app) {
      app.postMessage({ type: 'dot:open', search: target.search })
      await app.focus()
    } else {
      await self.clients.openWindow(target.href)
    }
  })())
})
