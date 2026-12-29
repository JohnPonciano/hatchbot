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

  // Montar pelo Marketplace já deixa a habilidade fixada, e toda resposta do bot mostra que ela está em uso.
  await page.locator('.template-card').filter({ hasText: 'Cliente achou caro' }).getByRole('button').click()
  await page.getByLabel('Criar um agente do zero com esta habilidade').check()
  const seller = `Karen ${Date.now().toString(36)}`
  await page.getByLabel('Nome do agente').fill(seller)
  await page.getByRole('dialog').getByRole('textbox', { name: 'Instruções' }).fill('Atenda os clientes. O plano custa R$300/mês. Nunca dê desconto sem autorização.')
  await dot.button('Criar agente com a habilidade').click()
  await page.getByRole('heading', { name: `Fale com ${seller}` }).waitFor()
  dot.check(!await page.getByText('Checar o CRM').count(), 'o bot novo mostra atalho de outro assunto')
  await dot.shot('agente-montado')
  // Recarregar busca a lista de bots de novo: era aqui que a fixação sumia da tela.
  await page.reload()
  await page.getByRole('button', { name: new RegExp(`^${seller}`) }).click()
  await page.getByRole('heading', { name: `Fale com ${seller}` }).waitFor()
  await page.getByTitle('Configurações do bot').click()
  const settings = page.getByRole('dialog', { name: `Configurações de ${seller}` })
  await settings.getByRole('button', { name: 'Instruções', exact: true }).click()
  const pinned = settings.getByRole('checkbox', { name: /^Cliente achou caro/ })
  await pinned.waitFor()
  dot.check(await pinned.isChecked(), 'a habilidade montada abriu desmarcada em Configurar')
  await pinned.scrollIntoViewIfNeeded()
  await dot.shot('montada-e-fixada')
  await settings.getByRole('button', { name: 'Fechar' }).click()
  for (const [message, expected] of [
    ['achei R$300/mês muito caro, concorrente ofereceu R$180, conseguem desconto?', ['Cliente achou caro (sempre ligada)']],
    ['meu boleto está atrasado, posso pagar sexta?', ['Cliente achou caro (sempre ligada)', 'Cobrar com educação']],
  ]) {
    const index = await page.locator('.turn-steps').count()
    await dot.send(message)
    const steps = page.locator('.turn-steps').nth(index)
    await steps.locator('summary').click()
    for (const label of expected) await steps.getByText(`Habilidade: ${label}`).waitFor()
    dot.check(!await steps.getByText('Pesquisa ampla').count(), 'a pesquisa abriu sem ninguém pedir')
  }
  await dot.shot('habilidade-fixada-na-resposta')
}
