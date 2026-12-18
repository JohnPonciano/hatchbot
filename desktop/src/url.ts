import { isIP } from 'node:net'

// Porto de browser/service.py: o bot nunca navega para endereço interno,
// localhost ou IP privado — nem no computador da pessoa.

const INTERNAL_HOSTS = new Set(['localhost', 'api', 'browser', 'db', 'web', 'worker', 'bootstrap'])

function isPrivateIp(address: string): boolean {
  if (address.includes(':')) {
    const lower = address.toLowerCase()
    return lower === '::1' || lower.startsWith('fe8') || lower.startsWith('fe9') ||
      lower.startsWith('fea') || lower.startsWith('feb') || lower.startsWith('fc') ||
      lower.startsWith('fd') || lower.startsWith('ff')
  }
  const parts = address.split('.').map(Number)
  if (parts.length !== 4 || parts.some(Number.isNaN)) return false
  const [a, b] = parts
  return a === 10 || a === 127 || a === 0 ||
    (a === 172 && b >= 16 && b <= 31) ||
    (a === 192 && b === 168) ||
    (a === 169 && b === 254) ||
    (a === 100 && b >= 64 && b <= 127) ||
    a >= 224
}

export function isInternalUrl(raw: string): boolean {
  let host: string
  try {
    host = (new URL(raw).hostname || '').toLowerCase()
  } catch {
    return true
  }
  if (!host || INTERNAL_HOSTS.has(host) || host.endsWith('.internal') || host.endsWith('.local')) {
    return true
  }
  if (isIP(host)) return isPrivateIp(host)
  return false
}

/** Normaliza o endereço digitado pelo bot/usuário; null = não permitido. */
export function normalizeUrl(rawInput: string): string | null {
  let value = rawInput.trim().slice(0, 2048)
  if (!/^[a-zA-Z][a-zA-Z0-9+.-]*:\/\//.test(value)) {
    value = value.includes('.') && !value.includes(' ')
      ? `https://${value}`
      : `https://www.google.com/search?q=${value.replace(/ /g, '+')}`
  }
  let parts: URL
  try {
    parts = new URL(value)
  } catch {
    return null
  }
  const port = parts.port ? Number(parts.port) : null
  if ((parts.protocol !== 'http:' && parts.protocol !== 'https:') ||
      isInternalUrl(value) || parts.username || parts.password ||
      (port !== null &&![80, 443].includes(port))) {
    return null
  }
  if (parts.protocol === 'http:') {
    parts.protocol = 'https:'
    if (parts.port === '80') parts.port = ''
  }
  return parts.href
}
