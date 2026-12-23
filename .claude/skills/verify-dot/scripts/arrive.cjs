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

/** Etapa da empresa ao criar uma equipe: sem a ficha não passa; com ela, só confere. */
exports.companyStep = async (dot, filled = false) => {
  if (filled) {
    await dot.page.getByText('Vestido midi R$ 189').waitFor()
    await dot.page.waitForTimeout(400)
    await dot.shot('confere')
    return button(dot.page, 'Está certo').click()
  }
  await dot.page.getByRole('heading', { name: 'Conte sobre a empresa.' }).waitFor()
  await button(dot.page, 'Está certo').click()
  dot.check(await dot.page.getByRole('radio', { name: 'Serviços' }).evaluate(input => !input.checkValidity()), 'passou sem dizer o que a empresa vende')
  await dot.page.getByText('Serviços', { exact: true }).click()
  await dot.page.getByRole('textbox', { name: /Regras da agenda/ }).waitFor()
  await dot.page.waitForTimeout(400)
  await dot.shot('empresa')
  await dot.page.getByText('Produtos', { exact: true }).click()
  await dot.page.getByRole('textbox', { name: 'Ramo' }).fill('Loja de roupas')
  await dot.page.getByRole('textbox', { name: /Produtos, com preço/ }).fill('Vestido midi R$ 189')
  await button(dot.page, 'Está certo').click()
}
