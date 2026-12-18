import WebSocket from 'ws'
import { DesktopAgent, RpcError } from './agent'
import type { Settings } from './settings'

export type ConnectionStatus = 'disconnected' | 'connecting' | 'connected' | 'error'

type Dict = Record<string, unknown>

function platformName(): string {
  if (process.platform === 'win32') return 'windows'
  if (process.platform === 'darwin') return 'macos'
  return 'linux'
}

/** Liga o computador ao servidor: comandos RPC, tela do painel e heartbeat. */
export class DesktopConnection {
  status: ConnectionStatus = 'disconnected'
  private ws: WebSocket | null = null
  private pingTimer: ReturnType<typeof setInterval> | null = null
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null
  private attempts = 0
  private stopped = true

  constructor(
    private readonly getSettings: () => Settings,
    private readonly agent: DesktopAgent,
    private readonly version: string,
    private readonly onStatus: (status: ConnectionStatus) => void,
  ) {}

  start(): void {
    this.stopped = false
    this.connect()
  }

  stop(): void {
    this.stopped = true
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer)
    if (this.pingTimer) clearInterval(this.pingTimer)
    this.reconnectTimer = null
    this.pingTimer = null
    const ws = this.ws
    this.ws = null
    if (ws) ws.terminate()
    this.setStatus('disconnected')
  }

  restart(): void {
    this.stop()
    this.attempts = 0
    this.stopped = false
    this.connect()
  }

  publish(botId: string, message: Dict): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ kind: 'publish', bot_id: botId, message }))
    }
  }

  private setStatus(status: ConnectionStatus): void {
    this.status = status
    this.onStatus(status)
  }

  private connect(): void {
    const { serverUrl, token } = this.getSettings()
    if (!token) {
      this.setStatus('disconnected')
      return
    }
    this.setStatus('connecting')
    const url = `${serverUrl.replace(/^http/, 'ws')}/api/desktop/connect`
    const ws = new WebSocket(url, {
      headers: {
        'X-Desktop-Token': token,
        'X-Desktop-Platform': platformName(),
        'X-Desktop-Version': this.version,
      },
    })
    this.ws = ws
    ws.on('open', () => {
      this.attempts = 0
      this.setStatus('connected')
      if (this.pingTimer) clearInterval(this.pingTimer)
      this.pingTimer = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ kind: 'ping' }))
      }, 20_000)
    })
    ws.on('message', raw => { void this.onMessage(ws, raw.toString()) })
    ws.on('error', () => this.setStatus('error'))
    ws.on('close', () => {
      if (this.ws === ws) this.ws = null
      if (this.pingTimer) clearInterval(this.pingTimer)
      this.pingTimer = null
      if (!this.stopped) {
        this.setStatus('disconnected')
        this.scheduleReconnect()
      }
    })
  }

  private scheduleReconnect(): void {
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer)
    const delay = Math.min(30_000, 1000 * 2 ** this.attempts) + Math.random() * 500
    this.attempts += 1
    this.reconnectTimer = setTimeout(() => this.connect(), delay)
  }

  private async dispatch(method: string, params: Dict): Promise<unknown> {
    const agent = this.agent
    switch (method) {
      case 'profile_status': return agent.profileStatus(params)
      case 'delete_profile': return agent.deleteProfile(params)
      case 'agent_start': return agent.agentStart(params)
      case 'agent_status': return agent.agentStatus(params)
      case 'agent_control': return agent.agentControl(params)
      case 'agent_act': return agent.agentAct(params)
      case 'agent_finish': return agent.agentFinish(params)
      case 'agent_snapshot': return agent.agentSnapshot(params)
      case 'snapshot': return agent.snapshotPage(params)
      case 'agent_screenshot': return agent.agentScreenshot(params)
      case 'check': return agent.check(params)
      default: throw new RpcError(`Método desconhecido do computador: ${method}`, 400)
    }
  }

  private async onMessage(ws: WebSocket, raw: string): Promise<void> {
    let packet: Dict
    try {
      packet = JSON.parse(raw) as Dict
    } catch {
      return
    }
    const kind = String(packet.kind || '')
    if (kind === 'hello' || kind === 'pong') {
      this.setStatus('connected')
      return
    }
    if (kind === 'rpc') {
      const id = String(packet.id || '')
      const params = (packet.params && typeof packet.params === 'object' ? packet.params : {}) as Dict
      try {
        const result = await this.dispatch(String(packet.method || ''), params)
        ws.send(JSON.stringify({ kind: 'rpc_result', id, ok: true, result }))
      } catch (error) {
        const rpcError = error instanceof RpcError ? error : null
        ws.send(JSON.stringify({
          kind: 'rpc_result', id, ok: false,
          error: {
            message: (error instanceof Error ? error.message : 'O computador falhou na ação.').slice(0, 300),
            status: rpcError?.status ?? 502,
          },
        }))
      }
      return
    }
    if (kind === 'event') {
      const event = packet.event && typeof packet.event === 'object' ? packet.event as Dict : {}
      void this.agent.handleEvent(String(packet.bot_id || ''), event)
      return
    }
    if (kind === 'watch') {
      void this.agent.watch(String(packet.bot_id || ''), packet.on === true)
    }
  }
}
