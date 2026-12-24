/**
 * Teclado no celular. Com o teclado aberto, o app ocupa só a área visível. No iOS o Safari ainda
 * rola a página para cima, então o app fica preso ao topo dessa área (offsetTop).
 *
 * Com o teclado fechado a altura vem do CSS. No app instalado no iPhone, o `visualViewport` às
 * vezes guarda a altura antiga depois que o teclado some, e copiar esse valor deixava uma faixa
 * preta embaixo.
 */
const KEYBOARD_MIN = 120
const NOT_TYPED = 'button, checkbox, color, file, image, radio, range, reset, submit'.split(', ')

function typing() {
  const field = document.activeElement
  if (field instanceof HTMLInputElement) return !NOT_TYPED.includes(field.type)
  return field instanceof HTMLTextAreaElement || (field instanceof HTMLElement && field.isContentEditable)
}

export function followKeyboard(mobileLayout: string) {
  const viewport = window.visualViewport
  if (!viewport) return
  const root = document.documentElement
  let timer: number | undefined

  function clear() {
    root.style.removeProperty('--workspace-height')
    root.style.removeProperty('--workspace-top')
    root.classList.remove('keyboard-open')
  }
  function update() {
    if (!viewport) return
    const open = matchMedia(mobileLayout).matches && viewport.scale <= 1.01
      && typing() && window.innerHeight - viewport.height > KEYBOARD_MIN
    if (!open) {
      clear()
      if (window.scrollY !== 0 && matchMedia(mobileLayout).matches) window.scrollTo(0, 0)
      return
    }
    root.style.setProperty('--workspace-height', `${Math.round(viewport.height)}px`)
    root.style.setProperty('--workspace-top', `${Math.round(viewport.offsetTop)}px`)
    root.classList.add('keyboard-open')
    if (window.scrollY !== 0 && viewport.offsetTop === 0) window.scrollTo(0, 0)
  }
  // O iOS nem sempre avisa que o teclado fechou. A espera deixa o foco passar de um campo a outro.
  function focusChanged() {
    window.clearTimeout(timer)
    timer = window.setTimeout(update, 120)
  }

  update()
  viewport.addEventListener('resize', update)
  viewport.addEventListener('scroll', update)
  document.addEventListener('focusin', focusChanged)
  document.addEventListener('focusout', focusChanged)
  return () => {
    window.clearTimeout(timer)
    viewport.removeEventListener('resize', update)
    viewport.removeEventListener('scroll', update)
    document.removeEventListener('focusin', focusChanged)
    document.removeEventListener('focusout', focusChanged)
    clear()
  }
}
