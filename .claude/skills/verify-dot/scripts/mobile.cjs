/* Celular: o app ocupa a tela toda, acompanha o teclado e nada é cortado para o lado. */
const WIDTHS = [320, 414]
const HEIGHT = 896

module.exports = async dot => {
  const { page, check } = dot
  // O Chromium não tem teclado virtual: a altura visível é simulada.
  await page.addInitScript(() => {
    const real = Object.getOwnPropertyDescriptor(VisualViewport.prototype, 'height').get
    Object.defineProperty(VisualViewport.prototype, 'height', { get() { return window.visibleHeight ?? real.call(this) } })
  })
  const visible = height => page.evaluate(value => {
    window.visibleHeight = value
    window.visualViewport.dispatchEvent(new Event('resize'))
  }, height)
  const appHeight = () => page.locator('.messenger').evaluate(element => Math.round(element.getBoundingClientRect().height))
  const waitHeight = expected => page.waitForFunction(value =>
    Math.round(document.querySelector('.messenger').getBoundingClientRect().height) === value, expected)

  await dot.login()
  await page.setViewportSize({ width: 414, height: HEIGHT })
  await waitHeight(HEIGHT)
  const field = page.getByRole('textbox', { name: 'Mensagem' })
  if (!await field.isVisible()) {
    await dot.button('Abrir bots e atalhos').click()
    await dot.button('ZaiZai').first().click()
  }
  await field.click()
  await visible(560)
  await waitHeight(560)
  await dot.shot('teclado')

  // O iOS instalado às vezes guarda uma altura menor depois que o teclado fecha.
  await visible(760)
  await field.blur()
  await waitHeight(HEIGHT)
  await visible(760)
  check(await appHeight() === HEIGHT, 'sobrou uma faixa embaixo com o teclado fechado')
  await visible(undefined)
  await dot.shot('conversa')

  for (const width of WIDTHS) {
    await page.setViewportSize({ width, height: HEIGHT })
    for (const name of ['Hoje', 'Aprovações', 'Tarefas', 'Integrações']) {
      await dot.button('Abrir bots e atalhos').click()
      await dot.menu(name)
      await page.getByRole('heading', { level: 1 }).first().waitFor()
      const spill = await page.locator('.stage').evaluate(stage => [stage, ...stage.querySelectorAll('.list-page')]
        .some(element => element.scrollWidth > element.clientWidth + 1))
      check(!spill, `${name} passa da largura em ${width}px`)
      await dot.shot(`${width}-${name}`)
    }
  }
}
