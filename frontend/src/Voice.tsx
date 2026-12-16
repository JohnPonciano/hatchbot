import { useCallback, useEffect, useRef, useState } from 'react'
import type { KeyboardEvent, PointerEvent } from 'react'
import { ArrowUp, AudioLines, Check, LoaderCircle, Mic, MicOff, PhoneOff, Play, X } from 'lucide-react'
import type { ReactNode } from 'react'
import { api, ApiError, voiceCallUrl } from './api'
import type { VoiceConfig, VoicePrefs, VoiceStyle } from './api'

const RATE = 16_000
const TAP_MS = 350
const CANCEL_SLIDE = 80
const MIN_SECONDS = 0.5
const WAVE_BARS = 28

/** Erro já explicado em português, pronto para aparecer na tela. */
class VoiceProblem extends Error {}

function micProblem(error: unknown) {
  const name = error instanceof DOMException ? error.name : ''
  if (name === 'NotAllowedError' || name === 'SecurityError') {
    return new VoiceProblem('Permita o uso do microfone nas configurações do navegador para mandar áudio.')
  }
  if (name === 'NotFoundError' || name === 'OverconstrainedError') return new VoiceProblem('Nenhum microfone encontrado neste aparelho.')
  if (name === 'NotReadableError' || name === 'AbortError') return new VoiceProblem('O microfone está em uso por outro app. Feche-o e tente de novo.')
  return new VoiceProblem('Não consegui abrir o microfone. Tente de novo.')
}

/**
 * Grava em PCM16 mono 16 kHz com um AudioWorklet (não usa MediaRecorder): o servidor recebe
 * exatamente o formato que a IA de voz espera, sem conversão no meio.
 */
class Recorder {
  private context?: AudioContext
  private stream?: MediaStream
  private node?: AudioWorkletNode
  private chunks: Int16Array[] = []
  private flushed?: () => void
  samples = 0

  /** Com onChunk, o áudio sai em blocos de 100 ms (ligação) em vez de ficar guardado. */
  constructor(
    private onLevel: (level: number, seconds: number) => void,
    private onChunk?: (pcm: Int16Array<ArrayBuffer>) => void,
  ) {}

  get audio() { return this.context }

  private silenced = false

  /** Mudo vale também antes do microfone abrir: a faixa já nasce desligada. */
  set muted(value: boolean) {
    this.silenced = value
    this.stream?.getAudioTracks().forEach(track => { track.enabled = !value })
  }

  static supported() {
    return !!navigator.mediaDevices?.getUserMedia && typeof AudioWorkletNode !== 'undefined' && typeof AudioContext !== 'undefined'
  }

  async start() {
    if (!window.isSecureContext) throw new VoiceProblem('O microfone só funciona com o site em HTTPS.')
    if (!Recorder.supported()) throw new VoiceProblem('Este navegador não grava áudio. Atualize-o ou use outro navegador.')
    // No iOS o AudioContext precisa nascer dentro do toque, antes de qualquer espera.
    const context = new AudioContext()
    this.context = context
    const resumed = context.resume().catch(() => undefined)
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      })
    } catch (error) {
      this.close()
      throw micProblem(error)
    }
    this.muted = this.silenced
    try {
      await resumed
      if (context.state !== 'running') await context.resume()
      await context.audioWorklet.addModule('/voice-recorder.js')
      const source = context.createMediaStreamSource(this.stream)
      const node = new AudioWorkletNode(context, 'voice-recorder', { processorOptions: { targetRate: RATE } })
      node.port.onmessage = (event: MessageEvent<{ pcm: Int16Array<ArrayBuffer>; level: number; final: boolean }>) => {
        const { pcm, level, final } = event.data
        if (pcm.length && this.onChunk) {
          this.samples += pcm.length
          this.onChunk(pcm)
        } else if (pcm.length) {
          this.chunks.push(pcm)
          this.samples += pcm.length
        }
        this.onLevel(level, this.samples / RATE)
        if (final) this.flushed?.()
      }
      source.connect(node)
      // Ligado na saída só para o navegador puxar o áudio; o worklet não escreve nada, então fica mudo.
      node.connect(context.destination)
      this.node = node
    } catch (error) {
      this.close()
      throw error instanceof VoiceProblem ? error : new VoiceProblem('Não consegui preparar a gravação neste navegador.')
    }
  }

  /** Para de gravar e devolve o áudio inteiro. */
  async stop(): Promise<Int16Array<ArrayBuffer>> {
    if (this.node) {
      const done = new Promise<void>(resolve => { this.flushed = resolve })
      this.node.port.postMessage('flush')
      await Promise.race([done, new Promise(resolve => window.setTimeout(resolve, 300))])
    }
    this.close()
    const pcm = new Int16Array(this.samples)
    let offset = 0
    for (const chunk of this.chunks) {
      pcm.set(chunk, offset)
      offset += chunk.length
    }
    this.chunks = []
    return pcm
  }

  /** Sinal sonoro curto: grave ao começar a gravar, agudo ao enviar. */
  blip(start: boolean) {
    const context = this.context
    if (!context || context.state !== 'running') return
    const osc = context.createOscillator()
    const gain = context.createGain()
    const now = context.currentTime
    osc.type = 'sine'
    osc.frequency.value = start ? 880 : 660
    gain.gain.setValueAtTime(0.0001, now)
    gain.gain.exponentialRampToValueAtTime(0.12, now + 0.015)
    gain.gain.exponentialRampToValueAtTime(0.0001, now + (start ? 0.12 : 0.08))
    osc.connect(gain).connect(context.destination)
    osc.start(now)
    osc.stop(now + (start ? 0.14 : 0.09))
  }

  close() {
    this.stream?.getTracks().forEach(track => track.stop())
    this.node?.disconnect()
    if (this.context && this.context.state !== 'closed') void this.context.close().catch(() => undefined)
    this.stream = undefined
    this.node = undefined
    this.context = undefined
  }
}

type Phase = 'idle' | 'starting' | 'recording' | 'paused' | 'sending'

function clock(seconds: number) {
  const whole = Math.floor(seconds)
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`
}

/** Liga para o servidor uma vez por conversa para saber se a voz está liberada. */
export function useVoiceConfig() {
  const [config, setConfig] = useState<VoiceConfig | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    api.voiceConfig(controller.signal).then(setConfig).catch(() => undefined)
    return () => controller.abort()
  }, [])
  return config
}

/**
 * Microfone do chat. Toque rápido: começa a gravar e mostra cancelar/enviar.
 * Segurar: grava enquanto o dedo estiver no botão, solta para enviar, arrasta para o lado para cancelar.
 */
export function VoiceInput({ config, botId, disabled, onText, onActive, report }: {
  config: VoiceConfig
  botId?: string
  disabled: boolean
  onText: (text: string) => void
  onActive: (active: boolean) => void
  report: (error: unknown) => void
}) {
  const [phase, setPhaseState] = useState<Phase>('idle')
  const [seconds, setSeconds] = useState(0)
  const [levels, setLevels] = useState<number[]>([])
  const [holding, setHolding] = useState(false)
  const [sliding, setSliding] = useState(false)
  const phaseRef = useRef<Phase>('idle')
  const recorder = useRef<Recorder | null>(null)
  const paused = useRef<Int16Array<ArrayBuffer> | null>(null)
  const hold = useRef<{ x: number; at: number; id: number } | null>(null)
  const sending = useRef<AbortController | null>(null)
  const finishRef = useRef<() => void>(() => undefined)

  const setPhase = useCallback((next: Phase) => {
    phaseRef.current = next
    setPhaseState(next)
    onActive(next !== 'idle')
  }, [onActive])

  const reset = useCallback(() => {
    recorder.current?.close()
    recorder.current = null
    paused.current = null
    hold.current = null
    setHolding(false)
    setSliding(false)
    setSeconds(0)
    setLevels([])
    setPhase('idle')
  }, [setPhase])

  const cancel = useCallback(() => {
    sending.current?.abort()
    sending.current = null
    reset()
  }, [reset])

  async function begin() {
    if (phaseRef.current !== 'idle') return
    setPhase('starting')
    const next = new Recorder((level, elapsed) => {
      setSeconds(elapsed)
      setLevels(current => [...current.slice(-(WAVE_BARS - 1)), Math.min(1, level * 4)])
      if (elapsed >= config.max_seconds) finishRef.current()
    })
    recorder.current = next
    try {
      await next.start()
      // A pessoa pode ter cancelado enquanto o navegador pedia permissão.
      if (recorder.current !== next) { next.close(); return }
      setPhase('recording')
      // Aviso de que gravou: bip + vibração curta (celular percebe na mão).
      next.blip(true)
      navigator.vibrate?.(40)
    } catch (error) {
      if (recorder.current === next) reset()
      report(error instanceof VoiceProblem ? new ApiError(0, error.message) : error)
    }
  }

  async function finish() {
    const current = phaseRef.current
    if (current !== 'recording' && current !== 'paused') return
    hold.current = null
    setHolding(false)
    recorder.current?.blip(false)
    setPhase('sending')
    const pcm = current === 'paused' ? paused.current : await recorder.current?.stop()
    recorder.current = null
    paused.current = null
    if (!pcm || pcm.length < RATE * MIN_SECONDS) {
      reset()
      report(new ApiError(0, 'Áudio muito curto. Segure o microfone enquanto fala.'))
      return
    }
    const controller = new AbortController()
    sending.current = controller
    try {
      const { text } = await api.transcribe(pcm, botId, controller.signal)
      if (controller.signal.aborted) return
      reset()
      if (text.trim()) onText(text.trim())
      else report(new ApiError(0, 'Não entendi nada no áudio. Tente falar mais perto do microfone.'))
    } catch (error) {
      if (controller.signal.aborted) return
      reset()
      report(error)
    } finally {
      if (sending.current === controller) sending.current = null
    }
  }
  useEffect(() => { finishRef.current = () => void finish() })

  // Aba em segundo plano: o celular corta o microfone. Guarda o que já foi gravado e espera a pessoa decidir.
  useEffect(() => {
    function hidden() {
      if (!document.hidden || phaseRef.current !== 'recording') return
      const active = recorder.current
      recorder.current = null
      hold.current = null
      setHolding(false)
      setPhase('paused')
      void active?.stop().then(pcm => { paused.current = pcm })
    }
    document.addEventListener('visibilitychange', hidden)
    return () => document.removeEventListener('visibilitychange', hidden)
  }, [setPhase])

  useEffect(() => () => {
    sending.current?.abort()
    recorder.current?.close()
  }, [])

  function pointerDown(event: PointerEvent<HTMLButtonElement>) {
    if (event.button !== 0 || disabled) return
    event.preventDefault()
    if (phaseRef.current === 'idle') {
      event.currentTarget.setPointerCapture(event.pointerId)
      hold.current = { x: event.clientX, at: Date.now(), id: event.pointerId }
      setHolding(true)
      void begin()
    } else if (phaseRef.current === 'recording' || phaseRef.current === 'paused') {
      void finish()
    }
  }

  function pointerUp(event: PointerEvent<HTMLButtonElement>) {
    const started = hold.current
    if (!started || started.id !== event.pointerId) return
    hold.current = null
    setHolding(false)
    setSliding(false)
    // Toque rápido (ou a permissão do microfone apareceu no meio): segue gravando com os botões na tela.
    if (Date.now() - started.at < TAP_MS || phaseRef.current === 'starting') return
    void finish()
  }

  function pointerMove(event: PointerEvent<HTMLButtonElement>) {
    const started = hold.current
    if (!started || started.id !== event.pointerId) return
    const slide = started.x - event.clientX
    setSliding(slide > CANCEL_SLIDE / 2)
    if (slide > CANCEL_SLIDE) cancel()
  }

  function pointerCancel(event: PointerEvent<HTMLButtonElement>) {
    if (hold.current?.id === event.pointerId) cancel()
  }

  function keyboard(event: KeyboardEvent<HTMLButtonElement>) {
    if (event.key !== 'Enter' && event.key !== ' ') return
    event.preventDefault()
    if (phaseRef.current === 'idle') void begin()
    else void finish()
  }

  const active = phase !== 'idle'
  const remaining = config.max_seconds - seconds
  const hint = phase === 'starting' ? 'Abrindo o microfone…'
    : phase === 'paused' ? 'Gravação pausada'
    : phase === 'sending' ? 'Transcrevendo…'
    : holding ? (sliding ? 'Solte para cancelar' : '‹ Deslize para cancelar')
    : remaining <= 10 ? `Faltam ${Math.ceil(remaining)} s`
    : seconds < 2 ? 'Gravando — fale agora'
    : 'Gravando'
  return <>
    {active && <div className={`voice-bar phase-${phase} ${holding ? 'holding' : ''} ${sliding ? 'sliding' : ''}`} role="status" aria-live="polite">
      <button type="button" className="voice-cancel" aria-label="Cancelar áudio" title="Cancelar" onClick={cancel}><X size={17} /></button>
      {phase === 'sending'
        ? <span className="voice-sending"><LoaderCircle size={16} className="spin" /> Transcrevendo…</span>
        : <>
          <span className={`voice-dot ${phase === 'recording' ? 'live' : ''}`} aria-hidden="true" />
          <span className="voice-time">{clock(seconds)}<small> / {clock(config.max_seconds)}</small></span>
          <span className="voice-wave" aria-hidden="true">
            {Array.from({ length: WAVE_BARS }, (_, index) => {
              const level = levels[index - (WAVE_BARS - levels.length)] ?? 0
              return <i key={index} style={{ transform: `scaleY(${Math.max(0.12, level)})` }} />
            })}
          </span>
          <span className="voice-hint">{hint}</span>
        </>}
    </div>}
    <button type="button"
      className={`primary send-button voice-button ${active ? 'active' : ''} ${holding ? 'holding' : ''}`}
      disabled={(disabled && !active) || phase === 'sending' || phase === 'starting' && !holding}
      aria-label={active ? 'Enviar áudio' : 'Gravar áudio (toque, ou segure e solte para enviar)'}
      title={active ? 'Enviar áudio' : 'Gravar áudio'}
      onPointerDown={pointerDown} onPointerUp={pointerUp} onPointerMove={pointerMove} onPointerCancel={pointerCancel}
      onKeyDown={keyboard} onContextMenu={event => event.preventDefault()}>
      {phase === 'sending' ? <LoaderCircle size={18} className="spin" />
        : active && !holding ? <ArrowUp size={19} /> : <Mic size={18} />}
    </button>
  </>
}

type CallState = 'connecting' | 'listening' | 'thinking' | 'speaking' | 'ended'
type CallEvent =
  | { type: 'ready'; max_seconds: number }
  | { type: 'state'; state: Exclude<CallState, 'connecting' | 'ended'> }
  | { type: 'user'; text: string }
  | { type: 'bot.delta'; text: string }
  | { type: 'bot'; text: string; interrupted?: boolean }
  | { type: 'interrupt' }
  | { type: 'ended'; reason: string }
  | { type: 'error'; message: string }
  | { type: 'notice'; message: string }

const callLabels: Record<CallState, string> = {
  connecting: 'Conectando…', listening: 'Ouvindo', thinking: 'Pensando…', speaking: 'Falando', ended: 'Ligação encerrada',
}

/**
 * Ligação por voz: o microfone sobe em PCM16 16 kHz pelo WebSocket da nossa API, a voz do bot
 * desce em PCM16 24 kHz e toca pelo Web Audio. Se a pessoa fala por cima, o servidor manda
 * "interrupt" e o que estava tocando para na hora.
 */
function CallSession({ botId, botName, avatar, onClose, muted, onMute, stopping, onStopped }: {
  botId?: string
  botName: string
  avatar: ReactNode
  onClose: (saved: boolean) => void
  /** Fica com o pai: trocar a voz recria a sessão e o mudo tem que continuar valendo. */
  muted: boolean
  onMute: (muted: boolean) => void
  /** O pai pediu para encerrar (troca de voz): desliga e avisa em onStopped quando o servidor fechar. */
  stopping: boolean
  onStopped: () => void
}) {
  const [state, setState] = useState<CallState>('connecting')
  const [seconds, setSeconds] = useState(0)
  const [limit, setLimit] = useState(0)
  const [problem, setProblem] = useState('')
  const [heard, setHeard] = useState('')
  const [said, setSaid] = useState('')
  const [level, setLevel] = useState(0)
  const socket = useRef<WebSocket | null>(null)
  const recorder = useRef<Recorder | null>(null)
  const playing = useRef<AudioBufferSourceNode[]>([])
  const playhead = useRef(0)
  const saved = useRef(false)
  const mutedRef = useRef(muted)
  const stoppingRef = useRef(stopping)
  const closeRef = useRef(onClose)
  const stoppedRef = useRef(onStopped)
  useEffect(() => { closeRef.current = onClose; stoppedRef.current = onStopped })
  useEffect(() => {
    mutedRef.current = muted
    if (recorder.current) recorder.current.muted = muted
  }, [muted])

  const silence = useCallback(() => {
    playing.current.forEach(source => { try { source.stop() } catch { /* já parou */ } })
    playing.current = []
    playhead.current = 0
  }, [])

  const play = useCallback((data: ArrayBuffer) => {
    const context = recorder.current?.audio
    if (!context || data.byteLength < 2) return
    const pcm = new Int16Array(data, 0, data.byteLength >> 1)
    const buffer = context.createBuffer(1, pcm.length, 24_000)
    const channel = buffer.getChannelData(0)
    for (let index = 0; index < pcm.length; index++) channel[index] = pcm[index] / 0x8000
    const source = context.createBufferSource()
    source.buffer = buffer
    source.connect(context.destination)
    const at = Math.max(context.currentTime + 0.03, playhead.current)
    source.start(at)
    playhead.current = at + buffer.duration
    playing.current.push(source)
    source.onended = () => { playing.current = playing.current.filter(item => item !== source) }
  }, [])

  const hangUp = useCallback(() => {
    const ws = socket.current
    if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'hangup' }))
    else closeRef.current(saved.current)
  }, [])

  useEffect(() => {
    let finished = false
    const ws = new WebSocket(voiceCallUrl(botId))
    ws.binaryType = 'arraybuffer'
    socket.current = ws
    const next = new Recorder(
      value => setLevel(Math.min(1, value * 4)),
      pcm => { if (!mutedRef.current && !stoppingRef.current && ws.readyState === WebSocket.OPEN) ws.send(pcm) },
    )
    // Antes de abrir o microfone: se a ligação anterior estava muda, esta já começa muda.
    next.muted = mutedRef.current
    recorder.current = next
    // O microfone abre já no toque em "Ligar" (o iOS exige), enquanto o servidor conecta.
    void next.start().catch((error: unknown) => {
      setProblem(error instanceof VoiceProblem ? error.message : 'Não consegui abrir o microfone.')
      setState('ended')
      ws.close()
    })
    ws.onmessage = event => {
      if (event.data instanceof ArrayBuffer) { play(event.data); return }
      let message: CallEvent
      try { message = JSON.parse(String(event.data)) as CallEvent } catch { return }
      if (message.type === 'ready') setLimit(message.max_seconds)
      else if (message.type === 'state') setState(message.state)
      else if (message.type === 'interrupt') silence()
      else if (message.type === 'user') { setHeard(message.text); setSaid('') }
      else if (message.type === 'bot.delta') setSaid(current => current + message.text)
      else if (message.type === 'bot') setSaid(message.text)
      else if (message.type === 'error' || message.type === 'notice') setProblem(message.message)
      else if (message.type === 'ended') { saved.current = true; finished = true; setState('ended') }
    }
    ws.onclose = () => {
      setState('ended')
      recorder.current?.close()
      if (stoppingRef.current) stoppedRef.current()
      else if (finished) window.setTimeout(() => closeRef.current(true), 700)
    }
    ws.onerror = () => setProblem(current => current || 'A ligação caiu. Tente de novo.')
    return () => {
      ws.onclose = null
      if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'hangup' }))
      ws.close()
      next.close()
      silence()
    }
  }, [botId, play, silence])

  // Troca de voz: desliga esta e só libera a próxima quando o servidor fechar (ele solta a vaga
  // de "uma ligação por pessoa" ao terminar). Se demorar, segue mesmo assim depois de 8 s.
  useEffect(() => {
    if (!stopping) return
    stoppingRef.current = true
    silence()
    const ws = socket.current
    if (!ws || ws.readyState === WebSocket.CLOSED) { stoppedRef.current(); return }
    if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'hangup' }))
    const fallback = window.setTimeout(() => { ws.onclose = null; ws.close(); stoppedRef.current() }, 8000)
    return () => window.clearTimeout(fallback)
  }, [stopping, silence])

  // Conta a partir do "ready" do servidor; trocar de estado (ouvindo/falando) não zera o relógio.
  const live = state !== 'connecting' && state !== 'ended'
  useEffect(() => {
    if (!live) return
    const started = Date.now() - seconds * 1000
    const timer = window.setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 500)
    return () => window.clearInterval(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- só reinicia quando a ligação entra ou sai do ar
  }, [live])

  function toggleMute() {
    const value = !mutedRef.current
    mutedRef.current = value
    if (recorder.current) recorder.current.muted = value
    onMute(value)
  }

  const ended = state === 'ended'
  return <div className="call-screen" role="dialog" aria-modal="true" aria-label={`Ligação com ${botName}`}>
    <div className={`call-avatar state-${state}`} style={{ ['--level' as string]: state === 'listening' && !muted ? level : 0 }}>{avatar}</div>
    <h2>{botName}</h2>
    <p className="call-state" aria-live="polite">{stopping ? 'Trocando a voz…' : problem && ended ? problem : muted && !ended ? 'Microfone mudo' : callLabels[state]}</p>
    <p className="call-timer">{clock(seconds)}{limit ? <small> / {clock(limit)}</small> : null}</p>
    <div className="call-captions" aria-live="polite">
      {heard && <p className="call-heard">{heard}</p>}
      {said && <p className="call-said">{said}</p>}
      {problem && !ended && <p className="call-problem">{problem}</p>}
    </div>
    <div className="call-actions">
      {ended
        ? <button className="secondary" onClick={() => onClose(saved.current)}>Fechar</button>
        : <>
          <button className={`call-round ${muted ? 'on' : ''}`} onClick={toggleMute} aria-pressed={muted}
            aria-label={muted ? 'Ligar microfone' : 'Silenciar microfone'}>{muted ? <MicOff size={22} /> : <Mic size={22} />}</button>
          <button className="call-round end" onClick={hangUp} aria-label="Encerrar ligação"><PhoneOff size={24} /></button>
        </>}
    </div>
    <p className="call-note">A conversa fica salva no chat. Nesta versão o bot só conversa: ações e ferramentas, peça pelo chat.</p>
  </div>
}

/** Ligação com o botão "Voz": trocar a voz ou o jeito de falar reconecta a ligação. */
export function VoiceCall({ config, botId, botName, avatar, onClose }: {
  config: VoiceConfig
  botId?: string
  botName: string
  avatar: ReactNode
  onClose: (saved: boolean) => void
}) {
  const [round, setRound] = useState(0)
  const [picking, setPicking] = useState(false)
  const [muted, setMuted] = useState(false)
  const [stopping, setStopping] = useState(false)
  const savedAny = useRef(false)
  return <>
    <CallSession key={round} botId={botId} botName={botName} avatar={avatar}
      muted={muted} onMute={setMuted} stopping={stopping}
      onStopped={() => { setStopping(false); setRound(value => value + 1) }}
      onClose={saved => onClose(saved || savedAny.current)} />
    {config.voices.length > 1 && <button className="call-voice-button" disabled={stopping} onClick={() => setPicking(true)} aria-label="Escolher a voz"><AudioLines size={16} /> Voz</button>}
    {config.voices.length > 1 && picking && <VoicePicker config={config} botId={botId} botName={botName} onClose={() => setPicking(false)}
      onApplied={() => { savedAny.current = true; setPicking(false); setStopping(true) }} />}
  </>
}

/** Amostras já tocadas nesta aba: ouvir de novo não gasta créditos. */
const samples = new Map<string, Promise<ArrayBuffer>>()
const sample: { context: AudioContext | null; source: AudioBufferSourceNode | null } = { context: null, source: null }

function stopSample() {
  try { sample.source?.stop() } catch { /* já parou */ }
  sample.source = null
}

/** Toca pelo Web Audio: a política de segurança do site não deixa usar URL blob em <audio>. */
async function playSample(prefs: VoicePrefs, current: () => boolean, ended: () => void) {
  stopSample()
  const context = sample.context ?? new AudioContext()
  sample.context = context
  void context.resume()
  const key = `${prefs.voice}|${prefs.style}`
  let pending = samples.get(key)
  if (!pending) {
    pending = api.voicePreview(prefs)
    samples.set(key, pending)
    pending.catch(() => samples.delete(key))
  }
  const buffer = await context.decodeAudioData((await pending).slice(0))
  if (!current()) return
  stopSample()
  const source = context.createBufferSource()
  source.buffer = buffer
  source.connect(context.destination)
  source.onended = ended
  sample.source = source
  source.start()
}

/**
 * Escolha de voz e jeito de falar. Ao escolher, toca uma amostra na hora (escolher outra
 * corta a anterior). O ▶ de cada voz toca de novo.
 */
export function VoiceChooser({ config, value, onChange }: {
  config: VoiceConfig
  value: VoicePrefs
  onChange: (value: VoicePrefs) => void
}) {
  const [playing, setPlaying] = useState<string | null>(null)
  const [problem, setProblem] = useState('')
  const turn = useRef(0)

  useEffect(() => () => { turn.current++; stopSample() }, [])

  async function listen(prefs: VoicePrefs) {
    const mine = ++turn.current
    setProblem('')
    setPlaying(prefs.voice)
    try {
      await playSample(prefs, () => mine === turn.current, () => { if (mine === turn.current) setPlaying(null) })
    } catch (error) {
      if (mine !== turn.current) return
      setProblem(error instanceof ApiError ? error.message : 'Não consegui tocar a amostra.')
      setPlaying(null)
    }
  }

  function choose(next: VoicePrefs) {
    onChange(next)
    void listen(next)
  }

  return <div className="voice-chooser">
    <p className="voice-picker-label">Jeito de falar</p>
    <div className="voice-styles">
      {config.styles.map(style => <button key={style.id} type="button"
        className={`voice-style ${value.style === style.id ? 'on' : ''}`} aria-pressed={value.style === style.id}
        onClick={() => choose({ ...value, style: style.id as VoiceStyle })}>{style.label}</button>)}
    </div>
    <p className="voice-picker-label">Voz</p>
    <ul className="voice-options">
      {config.voices.map(option => <li key={option.id || 'default'} className={value.voice === option.id ? 'on' : ''}>
        <button type="button" className="voice-option" aria-pressed={value.voice === option.id}
          onClick={() => choose({ ...value, voice: option.id })}>
          <span className="voice-check">{value.voice === option.id && <Check size={14} />}</span>{option.label}
        </button>
        <button type="button" className="icon-button" aria-label={`Ouvir ${option.label}`} title="Ouvir amostra"
          onClick={() => void listen({ ...value, voice: option.id })}>
          {playing === option.id ? <LoaderCircle size={15} className="spin" /> : <Play size={15} />}
        </button>
      </li>)}
    </ul>
    {problem && <p className="call-problem">{problem}</p>}
  </div>
}

/** Carrega a voz salva de um bot (ou da ZaiZai, sem botId). */
export function useVoicePrefs(botId: string | undefined, enabled: boolean) {
  const [prefs, setPrefs] = useState<VoicePrefs | null>(null)
  const [initial, setInitial] = useState<VoicePrefs | null>(null)
  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    api.voicePrefs(botId, controller.signal).then(value => { setPrefs(value); setInitial(value) })
      .catch(() => {
        if (controller.signal.aborted) return
        const fallback: VoicePrefs = { voice: '', style: 'natural' }
        setPrefs(fallback)
        setInitial(fallback)
      })
    return () => controller.abort()
  }, [botId, enabled])
  const changed = !!prefs && !!initial && (prefs.voice !== initial.voice || prefs.style !== initial.style)
  return { prefs, setPrefs, changed }
}

function VoicePicker({ config, botId, botName, onClose, onApplied }: {
  config: VoiceConfig
  botId?: string
  botName: string
  onClose: () => void
  onApplied: () => void
}) {
  const { prefs, setPrefs, changed } = useVoicePrefs(botId, true)
  const [problem, setProblem] = useState('')
  const [saving, setSaving] = useState(false)

  async function apply() {
    if (!prefs) return
    if (!changed) { onClose(); return }
    setSaving(true)
    try {
      await api.saveVoicePrefs(botId, prefs)
      onApplied()
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : 'Não consegui salvar a voz.')
      setSaving(false)
    }
  }

  return <div className="voice-picker" role="dialog" aria-modal="true" aria-label={`Voz de ${botName}`}>
    <div className="voice-picker-card">
      <h3>Voz de {botName}</h3>
      {!prefs ? <p className="loading">Carregando…</p> : <>
        <VoiceChooser config={config} value={prefs} onChange={setPrefs} />
        {problem && <p className="call-problem">{problem}</p>}
        <p className="voice-picker-note">Ao aplicar, a ligação reconecta com a nova voz.</p>
        <div className="voice-picker-actions">
          <button type="button" className="secondary" onClick={onClose}>Cancelar</button>
          <button type="button" className="primary" disabled={saving} onClick={() => void apply()}>{saving ? 'Salvando…' : 'Aplicar'}</button>
        </div>
      </>}
    </div>
  </div>
}
