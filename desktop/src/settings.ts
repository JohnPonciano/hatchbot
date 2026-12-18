import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

export interface Settings {
  serverUrl: string
  token: string
}

export const DEFAULT_SERVER_URL = 'https://zaizai.xunseen.com'

export function settingsPath(userDataDir: string): string {
  return join(userDataDir, 'settings.json')
}

export function loadSettings(userDataDir: string): Settings {
  const path = settingsPath(userDataDir)
  if (!existsSync(path)) return { serverUrl: DEFAULT_SERVER_URL, token: '' }
  try {
    const parsed = JSON.parse(readFileSync(path, 'utf8')) as Partial<Settings>
    return {
      serverUrl: typeof parsed.serverUrl === 'string' && parsed.serverUrl.trim()
        ? parsed.serverUrl.trim().replace(/\/$/, '') : DEFAULT_SERVER_URL,
      token: typeof parsed.token === 'string' ? parsed.token.trim() : '',
    }
  } catch {
    return { serverUrl: DEFAULT_SERVER_URL, token: '' }
  }
}

export function saveSettings(userDataDir: string, settings: Settings): void {
  mkdirSync(userDataDir, { recursive: true })
  writeFileSync(settingsPath(userDataDir), JSON.stringify(settings, null, 2), 'utf8')
}
