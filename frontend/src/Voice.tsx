import { useCallback, useEffect, useRef, useState } from 'react'
import type { KeyboardEvent, PointerEvent } from 'react'
import { ArrowUp, LoaderCircle, Mic, X } from 'lucide-react'
import { api, ApiError } from './api'
import type { VoiceConfig } from './api'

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

  constructor(private onLevel: (level: number, seconds: number) => void) {}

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
    try {
      await resumed
      if (context.state !== 'running') await context.resume()
      await context.audioWorklet.addModule('/voice-recorder.js')
      const source = context.createMediaStreamSource(this.stream)
      const node = new AudioWorkletNode(context, 'voice-recorder', { processorOptions: { targetRate: RATE } })
      node.port.onmessage = (event: MessageEvent<{ pcm: Int16Array; level: number; final: boolean }>) => {
        const { pcm, level, final } = event.data
        if (pcm.length) {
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
    : 'Gravando'
  return <>
    {active && <div className={`voice-bar phase-${phase} ${holding ? 'holding' : ''} ${sliding ? 'sliding' : ''}`} role="status" aria-live="polite">
      <button type="button" className="voice-cancel" aria-label="Cancelar áudio" title="Cancelar" onClick={cancel}><X size={17} /></button>
      {phase === 'sending'
        ? <span className="voice-sending"><LoaderCircle size={16} className="spin" /> Transcrevendo…</span>
        : <>
          <span className={`voice-dot ${phase === 'recording' ? 'live' : ''}`} aria-hidden="true" />
          <span className="voice-time">{clock(seconds)}</span>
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
