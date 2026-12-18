const desk = window.zaiDesk
const statusEl = document.getElementById('status')
const browserEl = document.getElementById('browser-info')
const serverInput = document.getElementById('server-url')
const tokenInput = document.getElementById('token')
const openButton = document.getElementById('open-web')
const unpairButton = document.getElementById('unpair')
const saveButton = document.getElementById('save')

function setStatus(text, kind) {
  statusEl.textContent = text || ''
  statusEl.className = 'status' + (kind ? ' ' + kind : '')
}

function render(state) {
  if (!state) return
  serverInput.value = state.serverUrl || ''
  if (state.paired) tokenInput.value = '•••••••• (pareado)'
  openButton.classList.toggle('hidden', !state.paired)
  unpairButton.classList.toggle('hidden', !state.paired)
  if (state.browser) {
    browserEl.textContent = 'Navegador encontrado: ' + state.browser + ' (perfil separado do ZaiZai).'
    browserEl.className = 'status ok'
  } else {
    browserEl.textContent = 'Nenhum Chrome/Edge encontrado neste computador. Instale o Google Chrome ou o Microsoft Edge para os bots navegarem por aqui.'
    browserEl.className = 'status err'
  }
  if (state.paired) {
    setStatus(state.status === 'connected' ? 'Conectado. Os bots já podem usar este computador.' : 'Pareado — conectando…', state.status === 'connected' ? 'ok' : '')
  }
}

document.getElementById('pair-form').addEventListener('submit', async event => {
  event.preventDefault()
  if (!desk) {
    setStatus('Abra esta tela pelo aplicativo ZaiZai.', 'err')
    return
  }
  saveButton.disabled = true
  setStatus('Conectando…')
  try {
    const token = tokenInput.value.startsWith('•') ? '' : tokenInput.value
    const state = await desk.savePairing(serverInput.value, token)
    render(state)
  } catch (error) {
    setStatus(String(error && error.message ? error.message : error), 'err')
  } finally {
    saveButton.disabled = false
  }
})

openButton.addEventListener('click', () => { if (desk) void desk.openWeb() })
unpairButton.addEventListener('click', async () => {
  if (!desk) return
  tokenInput.value = ''
  render(await desk.unpair())
  setStatus('Computador despareado.')
})

if (desk) {
  desk.getState().then(render).catch(() => setStatus('Não consegui ler o estado do app.', 'err'))
} else {
  setStatus('Pré-visualização: abra esta tela pelo aplicativo ZaiZai.', 'err')
}
