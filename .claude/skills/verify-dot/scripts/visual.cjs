// O que já quebrou no visual e não pode voltar: mede na tela, no computador, no celular e com o teclado aberto.
module.exports = async dot => {
  const p = dot.page
  const box = async locator => (await locator.boundingBox()) ?? { x: -1, y: -1, width: 0, height: 0 }
  const inside = async (locator, what) => {
    const { y, height } = await box(locator)
    dot.check(y >= 0 && height > 0 && y + height <= p.viewportSize().height + 1, `${what} ficou fora da tela`)
  }
  const account = async item => {
    const back = dot.button('Abrir bots e atalhos')
    if (await back.isVisible()) { await back.click(); await p.waitForTimeout(450) }
    await p.locator('button.rail-user').click()
    await p.waitForTimeout(250)
    if (item) await p.getByRole('menuitem', { name: item, exact: true }).click()
  }
  const open = async (size, item) => { await p.setViewportSize(size); await p.goto(dot.base); await p.locator('.composer').waitFor(); await account(item) }
  const wide = { width: 1920, height: 842 }, phone = { width: 390, height: 844 }, typing = { width: 390, height: 500 }

  await dot.login()
  const name = `Vera ${Date.now().toString(36)}`
  await dot.hatch(name)
  await dot.send('Oi')
  await dot.log.locator('.message.assistant').first().waitFor()

  for (const size of [wide, phone, typing]) {
    await open(size)
    await inside(p.getByRole('menuitem', { name: 'Sair' }), '"Sair"')
    await p.getByRole('menuitem', { name: 'Novidades' }).click()
    await p.waitForTimeout(350)
    await inside(dot.button('Entendi'), '"Entendi"')
  }

  for (const size of [wide, phone]) {
    await open(size, 'Integrações')
    const field = p.getByLabel('Buscar ferramentas')
    await field.waitFor()
    await p.waitForTimeout(600)
    const before = await box(field)
    await field.fill('agenda')
    const icon = await box(p.locator('.tool-search svg').first()), after = await box(field)
    dot.check(Math.abs(after.width - before.width) < 1 && icon.x + icon.width <= after.x + 1, `a busca mudou de tamanho ou cobriu a lupa: ${JSON.stringify({ before, after, icon })}`)
    dot.check(await p.locator('.stage-title').evaluate(item => getComputedStyle(item).opacity) === '0', 'o título aparece duas vezes')

    await open(size, 'Plataforma')
    await p.locator('.platform-tabs button', { hasText: 'Configurações' }).click()
    await p.locator('.platform-fields').nth(1).waitFor()
    const crossed = await p.locator('.platform-fields').evaluateAll(forms => forms.flatMap(form => {
      const boxes = [...form.children].map(item => item.getBoundingClientRect())
      return boxes.flatMap((a, i) => boxes.slice(i + 1).filter(b => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1))
    }).length)
    dot.check(crossed === 0, `${crossed} campos da Plataforma um em cima do outro`)
    await dot.shot(`configuracoes-${size.width}`)
  }

  // Quem está no fim da conversa continua vendo o fim quando algo muda de altura.
  for (const size of [phone, typing]) {
    await p.setViewportSize(phone)
    await p.goto(dot.base)
    await dot.button('Abrir bots e atalhos').click()
    await p.locator('.rail-row', { hasText: name }).first().click()
    await p.locator('.turn-steps').last().waitFor()
    await p.setViewportSize(size)
    await p.locator('.turn-steps summary').last().click()
    await p.waitForTimeout(400)
    const left = await p.locator('.chat-scroll').evaluate(item => item.scrollHeight - item.scrollTop - item.clientHeight)
    dot.check(left < 2, `o fim da conversa ficou ${left}px escondido`)
    await inside(p.locator('.composer textarea'), 'o campo de mensagem')
    await inside(p.locator('.composer .send-button, .composer .voice-button').last(), 'o botão de enviar')
    await dot.shot(`conversa-${size.height}`)
  }
}
