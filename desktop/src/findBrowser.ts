import { execFileSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join } from 'node:path'

export interface FoundBrowser {
  name: string
  path: string
}

function onPath(commands: string[]): string | null {
  for (const command of commands) {
    try {
      const found = execFileSync(process.platform === 'win32' ? 'where' : 'which', [command], {
        encoding: 'utf8',
      }).split(/\r?\n/)[0]?.trim()
      if (found && existsSync(found)) return found
    } catch {
      // próximo candidato
    }
  }
  return null
}

/** Chrome/Edge já instalado na máquina (nada é baixado: o perfil é nosso, o navegador é o deles). */
export function findBrowser(): FoundBrowser | null {
  const override = process.env.ZAZAI_BROWSER_PATH
  if (override && existsSync(override)) return { name: 'Chrome/Edge (definido manualmente)', path: override }

  if (process.platform === 'win32') {
    const candidates: [string, string][] = [
      ['Google Chrome', join(process.env.ProgramFiles || 'C:\\Program Files', 'Google\\Chrome\\Application\\chrome.exe')],
      ['Google Chrome', join(process.env['ProgramFiles(x86)'] || 'C:\\Program Files (x86)', 'Google\\Chrome\\Application\\chrome.exe')],
      ['Microsoft Edge', join(process.env['ProgramFiles(x86)'] || 'C:\\Program Files (x86)', 'Microsoft\\Edge\\Application\\msedge.exe')],
      ['Microsoft Edge', join(process.env.ProgramFiles || 'C:\\Program Files', 'Microsoft\\Edge\\Application\\msedge.exe')],
    ]
    if (process.env.LocalAppData) {
      candidates.push(['Google Chrome', join(process.env.LocalAppData, 'Google\\Chrome\\Application\\chrome.exe')])
    }
    for (const [name, path] of candidates) {
      if (existsSync(path)) return { name, path }
    }
    return null
  }

  if (process.platform === 'darwin') {
    const path = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
    if (existsSync(path)) return { name: 'Google Chrome', path }
    return null
  }

  const chrome = onPath(['google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser'])
  if (chrome) return { name: 'Google Chrome/Chromium', path: chrome }
  const edge = onPath(['microsoft-edge', 'microsoft-edge-stable'])
  if (edge) return { name: 'Microsoft Edge', path: edge }
  return null
}
