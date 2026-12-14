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
  if (!['message', 'notice', 'alert'].includes(data?.kind)) return
  const bot = typeof data.bot === 'string' && uuid.test(data.bot) ? data.bot : 'principal'
  const notice = data.kind === 'notice'
  const alert = data.kind === 'alert'
  const alertId = typeof data.event === 'string' && /^\d{1,19}$/.test(data.event) ? data.event : null
  // O conteúdo não viaja no push: o texto fica no app, atrás do login.
  event.waitUntil(self.registration.showNotification(alert ? 'ZaiZai: urgente' : 'ZaiZai', {
    body: alert ? 'O agente encontrou algo urgente. Toque para ver os detalhes.'
      : notice ? 'Você tem um novo aviso de checagem.' : 'Você recebeu uma resposta.',
    icon: '/icons/dot-192.png',
    badge: '/icons/dot-192.png',
    tag: alert ? 'dot-alert-' + bot + '-' + (alertId ?? Date.now()) : notice ? 'dot-notices' : 'dot-chat-' + bot,
    requireInteraction: alert,
    renotify: alert && !alertId,
    vibrate: alert ? [200, 100, 200, 100, 400] : undefined,
    data: { url: notice ? '/?page=notifications' : '/?bot=' + bot },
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
