import { join } from 'node:path'
import { app, BrowserWindow, Menu, Tray, ipcMain, nativeImage } from 'electron'
import { DesktopAgent } from './agent'
import { findBrowser } from './findBrowser'
import { loadSettings, saveSettings } from './settings'
import type { Settings } from './settings'
import { DesktopConnection } from './wsClient'
import type { ConnectionStatus } from './wsClient'

let window: BrowserWindow | null = null
let tray: Tray | null = null
let settings: Settings = { serverUrl: '', token: '' }
let connection: DesktopConnection | null = null
let agent: DesktopAgent | null = null
let quitting = false
let status: ConnectionStatus = 'disconnected'

function iconPath(): string {
  return join(__dirname, '..', 'build', 'icon.png')
}

function loadWeb(): void {
  if (!window) return
  void window.loadURL(settings.serverUrl)
}

function showPairing(): void {
  if (!window) return
  void window.loadFile(join(__dirname, '..', 'renderer', 'pairing.html'))
}

function appState(): Dict {
  return {
    serverUrl: settings.serverUrl,
    paired: Boolean(settings.token),
    status,
    browser: findBrowser()?.name ?? null,
    version: app.getVersion(),
  }
}

type Dict = Record<string, unknown>

function refreshTray(): void {
  if (!tray) return
  const state = appState()
  const label = state.paired
    ? `ZaiZai — ${state.status === 'connected' ? 'conectado' : 'desconectado'}`
    : 'ZaiZai — não pareado'
  tray.setToolTip(label)
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: 'Abrir o ZaiZai', click: () => { window?.show(); window?.focus(); loadWeb() } },
    { label: 'Parear este computador…', click: () => { window?.show(); showPairing() } },
    { type: 'separator' },
    { label: label, enabled: false },
    { type: 'separator' },
    { label: 'Sair', click: () => { quitting = true; app.quit() } },
  ]))
}

function createWindow(): void {
  window = new BrowserWindow({
    width: 1280,
    height: 860,
    minWidth: 900,
    minHeight: 600,
    title: 'ZaiZai',
    icon: nativeImage.createFromPath(iconPath()),
    backgroundColor: '#101012',
    autoHideMenuBar: false,
    webPreferences: {
      preload: join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  })
  window.on('close', event => {
    if (!quitting && tray) {
      event.preventDefault()
      window?.hide()
    }
  })
  window.on('closed', () => { window = null })
  if (settings.token) loadWeb()
  else showPairing()
}

function createTray(): void {
  const icon = nativeImage.createFromPath(iconPath())
  if (icon.isEmpty()) return
  tray = new Tray(icon.resize({ width: 20, height: 20 }))
  tray.on('click', () => {
    if (!window) createWindow()
    window?.show()
    window?.focus()
  })
  refreshTray()
}

function registerIpc(): void {
  ipcMain.handle('desktop:get-state', () => appState())
  ipcMain.handle('desktop:save-pairing', (_event, serverUrl: unknown, token: unknown) => {
    const url = String(serverUrl || '').trim().replace(/\/$/, '')
    const code = String(token || '').trim()
    if (!/^https?:\/\//.test(url)) throw new Error('Informe um endereço válido do servidor (https://…).')
    if (!code) throw new Error('Cole o código de pareamento gerado no ZaiZai.')
    settings = { serverUrl: url, token: code }
    saveSettings(app.getPath('userData'), settings)
    connection?.restart()
    refreshTray()
    loadWeb()
    return appState()
  })
  ipcMain.handle('desktop:open-web', () => {
    loadWeb()
    return appState()
  })
  ipcMain.handle('desktop:unpair', () => {
    settings = { ...settings, token: '' }
    saveSettings(app.getPath('userData'), settings)
    connection?.stop()
    refreshTray()
    showPairing()
    return appState()
  })
}

function appMenu(): Menu {
  return Menu.buildFromTemplate([
    {
      label: 'Arquivo',
      submenu: [
        { label: 'Recarregar', accelerator: 'CmdOrCtrl+R', click: () => window?.reload() },
        { label: 'Parear este computador…', click: showPairing },
        { type: 'separator' },
        { label: 'Sair', accelerator: 'CmdOrCtrl+Q', click: () => { quitting = true; app.quit() } },
      ],
    },
    {
      label: 'Ver',
      submenu: [
        { label: 'Tela cheia', accelerator: 'F11', click: () => window?.setFullScreen(!window.isFullScreen()) },
        { label: 'Recarregar a transmissão do navegador', click: () => window?.reload() },
      ],
    },
  ])
}

if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  app.on('second-instance', () => {
    if (!window) createWindow()
    window?.show()
    window?.focus()
  })

  app.whenReady().then(() => {
    settings = loadSettings(app.getPath('userData'))
    agent = new DesktopAgent(
      join(app.getPath('userData'), 'browser-profiles'),
      (botId, message) => connection?.publish(botId, message))
    connection = new DesktopConnection(
      () => settings,
      agent,
      app.getVersion(),
      next => {
        status = next
        refreshTray()
      })
    Menu.setApplicationMenu(appMenu())
    registerIpc()
    createWindow()
    createTray()
    if (settings.token) connection.start()
  })

  app.on('before-quit', () => {
    quitting = true
    connection?.stop()
    if (agent) void agent.closeAll()
  })

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow()
    window?.show()
  })
}
