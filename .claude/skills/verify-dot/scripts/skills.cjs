// Habilidades: o pedido óbvio já traz a certa, a resposta mostra qual foi e a pessoa pode fixar até três.
module.exports = async dot => {
  const page = dot.page
  await dot.login()
  // A conversa pode ter respostas de antes: espera o registro desta.
  const before = await page.locator('.turn-steps').count()
  await dot.send('Monta um orçamento de duas portas para o João')
  const done = page.locator('.turn-steps').nth(before)
  await done.locator('summary').click()
  await done.getByText('Habilidade: Montar orçamento').waitFor()
  await dot.shot('habilidade-na-resposta')

  const name = `Lia ${Date.now().toString(36)}`
  await dot.hatch(name)
  await page.getByTitle('Configurações do bot').click()
  const panel = page.getByRole('dialog', { name: `Configurações de ${name}` })
  await panel.getByRole('button', { name: 'Instruções', exact: true }).click()
  const groups = page.locator('.skill-group-list')
  await groups.first().waitFor()
  dot.check(await groups.count() === 2, 'as habilidades não vieram em dois grupos')
  await groups.first().locator('summary').click()
  await groups.first().getByText('Cliente achou caro').click()
  await groups.first().scrollIntoViewIfNeeded()
  await dot.shot('habilidades-do-bot')
  await panel.getByRole('button', { name: /^Salvar/ }).click()
  await page.waitForTimeout(800)
  dot.check(dot.sql(`SELECT skills::text FROM bots WHERE name = '${name}'`).includes('cliente-achou-caro'), 'a habilidade fixada não foi salva')

  if (await panel.count()) await panel.getByRole('button', { name: 'Fechar' }).click()
  await dot.menu('Marketplace')
  await dot.button('Habilidades').click()
  await page.getByRole('region', { name: 'Vendas e atendimento' }).getByRole('listitem').first().waitFor()
  dot.check(await page.getByRole('region', { name: 'Vendas e atendimento' }).getByRole('listitem').count() === 8, 'faltam habilidades de atendimento')
  dot.check(await page.getByRole('region', { name: 'Trabalho do dia a dia' }).getByRole('listitem').count() === 12, 'faltam habilidades de trabalho')
  await dot.shot('marketplace-habilidades')
}
