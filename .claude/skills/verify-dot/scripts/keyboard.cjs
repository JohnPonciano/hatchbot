// Teclado do iPhone: ele fecha sem avisar, e a tela não pode ficar cortada. O Chromium não tem o teclado, então
// a altura visível é simulada com os números de um iPhone de 414x896.
module.exports = async dot => {
  await dot.page.addInitScript(() => {
    const fake = Object.assign(new EventTarget(), { height: 896, offsetTop: 0, scale: 1, width: 414 })
    Object.defineProperty(window, 'visualViewport', { value: fake })
  })
  // O login espera a barra lateral, que no celular fica escondida.
  await dot.login()
  await dot.page.setViewportSize({ width: 414, height: 896 })
  await dot.page.reload()
  const box = dot.page.locator('.composer textarea')
  await box.waitFor()
  const height = () => dot.page.locator('.messenger').evaluate(element => element.getBoundingClientRect().height)
  const viewport = size => dot.page.evaluate(value => {
    visualViewport.height = value
    visualViewport.dispatchEvent(new Event('resize'))
  }, size)
  await box.focus()
  await viewport(578)
  await dot.page.waitForTimeout(150)
  dot.check(await height() === 578, `com o teclado, a tela ficou com ${await height()}`)
  await dot.shot('teclado')
  // Fecha sem o aviso de altura nova, como no iPhone. Depois chega um aviso atrasado com a altura velha.
  await box.blur()
  await dot.page.waitForTimeout(150)
  dot.check(await height() === 896, `sem o teclado, a tela ficou com ${await height()}`)
  await viewport(578)
  dot.check(await height() === 896, `o aviso atrasado cortou a tela em ${await height()}`)
  await dot.shot('fechado')
}
