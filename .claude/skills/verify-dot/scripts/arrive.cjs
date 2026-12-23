// Chegada de quem ainda não tem bots.
const button = (page, name) => page.getByRole('button', { name, exact: true })

/** Passa pelo primeiro acesso, ou fecha as novidades. Quem administra só pula depois de confirmar a empresa. */
exports.arrive = async page => {
  const [skip, news, start] = ['Pular por agora', 'Entendi', 'Começar'].map(name => button(page, name))
  await skip.or(news).or(start).first().waitFor()
  if (!await skip.or(news).first().isVisible()) {
    await start.click()
    const byHand = button(page, 'Preencher à mão')
    const right = button(page, 'Está certo')
    await byHand.or(right).waitFor()
    if (await byHand.isVisible()) await byHand.click()
    await right.click()
  }
  await skip.or(news).first().click()
}

/** Sem o nome da empresa não há saída: nem pular, nem bot avulso, nem seguir. */
exports.needsName = async dot => {
  const name = dot.page.getByRole('textbox', { name: 'Nome da empresa' })
  await name.waitFor()
  const registered = await name.inputValue()
  dot.check(registered !== '', 'o nome do cadastro não veio preenchido')
  await name.fill(' ')
  dot.check(await button(dot.page, 'Preencher ficha').isDisabled(), 'seguiu sem o nome da empresa')
  dot.check(await button(dot.page, 'Preencher à mão').isDisabled(), 'preencheu à mão sem o nome da empresa')
  for (const exit of ['Pular por agora', 'Criar um bot do zero']) dot.check(await button(dot.page, exit).count() === 0, `dá para sair sem o nome: ${exit}`)
  await dot.page.waitForTimeout(400)
  await dot.shot('sem-nome')
  await name.fill(registered)
}
