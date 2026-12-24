export const mobileLayout = '(max-width: 760px)'
/** Menos que isto é barra do navegador, não teclado. */
const KEYBOARD = 120
/** Campos em que o toque abre o teclado. Um iframe pode ter um campo dentro. */
const FIELDS = 'textarea, select, iframe, [contenteditable]:not([contenteditable="false"]), input:not([type="checkbox"], [type="radio"], [type="button"], [type="submit"], [type="file"], [type="range"], [type="color"])'

/**
 * Teclado no celular: o app fica preso à área visível, sem a página subir.
 *
 * O iPhone nem sempre avisa que o teclado fechou, e a altura menor ficava presa, com o resto da tela
 * preto. Por isso a altura informada só vale com um campo em foco. Fora disso, o CSS usa a tela inteira.
 */
export function followKeyboard(): () => void {
  const viewport = window.visualViewport
  if (!viewport) return () => {}
  const root = document.documentElement
  let timer = 0

  function clear() {
    root.style.removeProperty('--workspace-height')
    root.style.removeProperty('--workspace-top')
    root.classList.remove('keyboard-open')
  }
  function fit() {
    if (!viewport) return
    if (!matchMedia(mobileLayout).matches || viewport.scale > 1.01) return clear()
    if (!document.activeElement?.matches(FIELDS)) {
      clear()
      // O Safari sobe a página ao abrir o teclado e às vezes a deixa assim.
      if (window.scrollY !== 0) window.scrollTo(0, 0)
      return
    }
    root.style.setProperty('--workspace-height', `${Math.round(viewport.height)}px`)
    root.style.setProperty('--workspace-top', `${Math.round(viewport.offsetTop)}px`)
    root.classList.toggle('keyboard-open', window.innerHeight - viewport.height > KEYBOARD)
    if (window.scrollY !== 0 && viewport.offsetTop === 0) window.scrollTo(0, 0)
  }
  // Ao trocar de campo, o foco some por um instante: espera ele assentar.
  function settle() {
    window.clearTimeout(timer)
    timer = window.setTimeout(fit, 60)
  }
  function leave() {
    // O iOS fecha o teclado ao sair do app, mas mantém o campo em foco e a altura antiga.
    const field = document.activeElement
    if (document.hidden && root.classList.contains('keyboard-open') && field instanceof HTMLElement) field.blur()
    settle()
  }

  fit()
  viewport.addEventListener('resize', fit)
  viewport.addEventListener('scroll', fit)
  document.addEventListener('focusin', settle)
  document.addEventListener('focusout', settle)
  document.addEventListener('visibilitychange', leave)
  window.addEventListener('pageshow', settle)
  return () => {
    window.clearTimeout(timer)
    viewport.removeEventListener('resize', fit)
    viewport.removeEventListener('scroll', fit)
    document.removeEventListener('focusin', settle)
    document.removeEventListener('focusout', settle)
    document.removeEventListener('visibilitychange', leave)
    window.removeEventListener('pageshow', settle)
    clear()
  }
}
