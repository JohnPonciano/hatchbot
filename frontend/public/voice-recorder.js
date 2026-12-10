// Grava o microfone em PCM16 mono 16 kHz direto no navegador (AudioWorklet).
// Recebe o áudio na taxa do aparelho (44,1/48 kHz), tira a média de cada janela
// (um passa-baixas simples, suficiente para voz) e manda blocos de 100 ms para a página.
class VoiceRecorder extends AudioWorkletProcessor {
  constructor(options) {
    super()
    const target = options.processorOptions?.targetRate || 16000
    this.step = sampleRate / target
    this.position = 0
    this.sum = 0
    this.count = 0
    this.block = new Int16Array(Math.round(target / 10))
    this.filled = 0
    this.energy = 0
    this.port.onmessage = event => {
      if (event.data === 'flush') {
        this.send(true)
      }
    }
  }

  send(final) {
    const pcm = this.block.slice(0, this.filled)
    const level = this.filled ? Math.sqrt(this.energy / this.filled) : 0
    this.port.postMessage({ pcm, level, final }, [pcm.buffer])
    this.filled = 0
    this.energy = 0
  }

  process(inputs) {
    const channel = inputs[0] && inputs[0][0]
    if (!channel) return true
    for (let index = 0; index < channel.length; index++) {
      this.sum += channel[index]
      this.count++
      this.position++
      if (this.position < this.step) continue
      this.position -= this.step
      const value = Math.max(-1, Math.min(1, this.sum / this.count))
      this.sum = 0
      this.count = 0
      this.block[this.filled++] = value < 0 ? value * 0x8000 : value * 0x7fff
      this.energy += value * value
      if (this.filled === this.block.length) this.send(false)
    }
    return true
  }
}

registerProcessor('voice-recorder', VoiceRecorder)
