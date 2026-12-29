// Clientes: o acompanhamento só nasce do toque, para quando pedem e apagar tira do banco.
module.exports = async dot => {
  const page = dot.page
  await dot.login()
  const tag = Date.now().toString(36)
  const name = `Maria-${tag}`
  const day = new Date(Date.now() + 5 * 86_400_000).toLocaleDateString('sv', { timeZone: 'America/Sao_Paulo' })
  const rows = table => dot.sql(`SELECT count(*) FROM ${table} WHERE name = '${name}'`).trim()
  const post = (path, data) => page.request.post(`${dot.base}/api${path}`, { data, headers: { 'X-Dot-Request': '1' } })

  const made = await post('/bots', { name: `Cora ${tag}`, instructions: 'Cuida dos clientes.', focus: 'messages' })
  const bot = (await made.json()).id
  const said = await post('/chat', { bot_id: bot, content: `usa acompanhamento_propor customer=${name} kind=payment message=Oi_Maria_sua_mensalidade_${tag}_venceu second=Oi_Maria_conseguiu_ver_${tag}? starts=${day}` })
  dot.check(said.ok(), 'a mensagem não foi aceita')
  await post('/chat', { bot_id: bot, content: `Lembra: usa cliente_anotar do cliente: customer=${name} fact=prefere_tarde_${tag}` })
  await page.goto(dot.base)
  await page.getByRole('button', { name: new RegExp(`Cora ${tag}`) }).first().click()
  const card = page.locator('.goal-proposal').filter({ hasText: name })
  await card.getByRole('button', { name: 'Começar' }).waitFor()
  dot.check(dot.sql(`SELECT count(*) FROM followups f JOIN customers c ON c.id = f.customer_id WHERE c.name = '${name}'`).trim() === '0', 'começou antes do OK')
  await page.getByText(`Anotei sobre ${name}`).first().waitFor()
  dot.check(rows('customers') === '1', 'a anotação não criou o cliente')
  await dot.shot('acompanhamento-proposta')
  await card.getByRole('button', { name: 'Começar' }).click()
  await card.getByText('Acompanhando').waitFor()

  await dot.menu('Clientes')
  const item = page.getByRole('listitem', { name, exact: true })
  await item.getByText('Em andamento').waitFor()
  await item.getByText(`prefere_tarde_${tag}`).waitFor()
  await dot.shot('clientes')
  const daily = page.getByLabel('Acompanhamentos por dia')
  await daily.selectOption('5')
  await page.waitForFunction(() => document.querySelector('.customer-settings select')?.value === '5')
  dot.check(dot.sql(`SELECT daily FROM tool_limits l JOIN users u ON u.company_id = l.company_id WHERE u.email = 'ana@demo.local' AND l.tool = 'followups'`).trim() === '5', 'o limite não ficou')
  await daily.selectOption('10')

  await page.getByRole('button', { name: 'Acompanhar cliente' }).click()
  await page.getByLabel('Cliente', { exact: true }).fill(name)
  await page.getByLabel('Primeira mensagem').fill('Oi Maria, faltam [valor] da mensalidade')
  await page.getByRole('dialog').getByRole('button', { name: 'Começar' }).click()
  await page.getByRole('alert').getByText('colchetes').waitFor()
  await dot.shot('acompanhar-cliente')
  await page.getByRole('button', { name: 'Voltar', exact: true }).click()

  await item.getByRole('button', { name: 'Pediu para parar', exact: true }).click()
  await item.getByText('Pediu para não receber mais').waitFor()
  await dot.shot('cliente-parado')
  page.once('dialog', dialog => void dialog.accept())
  await item.getByRole('button', { name: 'Voltar a permitir' }).click()
  await item.getByRole('button', { name: 'Voltar a permitir' }).waitFor({ state: 'detached' })

  await item.getByRole('button', { name: 'Apagar memória' }).click()
  await dot.shot('apagar-memoria')
  await page.getByRole('dialog').getByRole('button', { name: 'Apagar memória' }).click()
  await item.waitFor({ state: 'detached' })
  dot.check(rows('customers') === '0', 'o cliente continuou no banco')
  dot.check(dot.sql(`SELECT count(*) FROM customer_notes WHERE content = 'prefere_tarde_${tag}'`).trim() === '0', 'a anotação continuou no banco')
}
