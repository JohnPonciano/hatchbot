// Espaço novo em uma empresa com a ficha pronta: nada dela aparece feito nem marcado.
module.exports = async dot => {
  const tag = Date.now().toString(36)
  const email = `nina-${tag}@demo.local`
  dot.sql(`WITH c AS (INSERT INTO companies (id, name, allow_external_ai, is_demo) VALUES (gen_random_uuid(), 'Clínica ${tag}', true, true) RETURNING id),
             p AS (INSERT INTO company_profiles (company_id, sells, segment, services, hours, delivery) SELECT id, 'services', 'Clínica de estética', 'Limpeza de pele R$ 180', 'Seg a sex, 9h às 18h', 'Pix' FROM c)
           INSERT INTO users (id, company_id, email, name, password_hash, role)
           SELECT gen_random_uuid(), c.id, '${email}', 'Nina', u.password_hash, 'admin' FROM c, users u WHERE u.email = 'ana@demo.local'`)
  const errors = []
  dot.page.on('pageerror', error => errors.push(String(error)))
  const done = () => dot.page.locator('.today-list li.done').count()

  await dot.login(email)
  await dot.menu('Hoje')
  await dot.page.locator('.today-list li.done', { hasText: 'ficha da empresa' }).waitFor()

  await dot.menu('Meus bots')
  await dot.button('Novo espaço').click()
  await dot.page.getByRole('textbox', { name: 'Nome' }).fill('Loja nova')
  await dot.button('Criar e abrir').click()
  await dot.page.getByText('Qual empresa este espaço atende?').waitFor()
  await dot.page.getByRole('radio', { name: /Clínica/ }).waitFor()
  dot.check(await dot.page.getByRole('radio', { checked: true }).count() === 0, 'uma empresa veio marcada')
  await dot.page.waitForTimeout(300)
  await dot.shot('empresa-do-espaco')
  await dot.button('Escolher depois').click()

  await dot.menu('Hoje')
  await dot.page.getByText('Escolha a empresa deste espaço').waitFor()
  dot.check(await done() === 0, 'o espaço novo nasceu com passo feito')
  await dot.page.waitForTimeout(300)
  await dot.shot('hoje-zerado')

  await dot.page.locator('.today-list li', { hasText: 'Escolha a empresa' }).getByRole('button').click()
  await dot.page.getByRole('radio', { name: /Outra empresa/ }).check()
  await dot.button('Continuar').click()
  await dot.page.getByRole('heading', { name: 'Nova ficha' }).waitFor()
  await dot.page.waitForTimeout(300)
  await dot.shot('ficha-nova')
  const dialog = dot.page.getByRole('dialog')
  await dialog.getByRole('textbox', { name: /Nome/ }).first().fill('Loja Sol')
  await dialog.getByText('Produtos', { exact: true }).click()
  await dialog.getByRole('textbox', { name: 'Ramo' }).fill('Loja de roupas')
  await dialog.getByRole('textbox', { name: /com preço/ }).fill('Vestido R$ 189')
  await dialog.getByRole('textbox', { name: 'Horário de atendimento' }).fill('Seg a sáb, 9h às 18h')
  await dot.button('Salvar ficha').click()
  await dot.page.getByText('Complete a ficha da empresa').waitFor()
  dot.check(dot.sql(`SELECT c.profile->>'name' FROM team_spaces t JOIN company_cards c ON c.id = t.card_id JOIN companies e ON e.id = t.company_id WHERE e.name = 'Clínica ${tag}'`) === 'Loja Sol', 'o espaço não ficou com a ficha nova')

  // A tela Empresa e a ficha abrem dentro do espaço.
  await dot.page.locator('.today-list li', { hasText: 'Complete a ficha' }).getByRole('button').click()
  await dot.page.getByRole('heading', { name: 'Fichas da empresa' }).waitFor()
  await dot.page.getByRole('button', { name: 'Editar ficha Loja Sol' }).click()
  await dot.page.getByRole('heading', { name: 'Loja Sol' }).waitFor()
  await dot.page.waitForTimeout(300)
  await dot.shot('empresa-no-espaco')
  dot.check(errors.length === 0, `erro na página: ${errors[0]}`)
}
