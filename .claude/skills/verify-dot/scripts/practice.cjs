// Primeira vitória sem conectar nada: a equipe nasce com uma resposta de teste para aprovar.
module.exports = async dot => {
  const tag = Date.now().toString(36)
  const email = `karen-${tag}@demo.local`
  const company = dot.sql(`WITH c AS (INSERT INTO companies (id, name, allow_external_ai, is_demo) VALUES (gen_random_uuid(), 'Clínica ${tag}', true, true) RETURNING id),
             p AS (INSERT INTO company_profiles (company_id, sells, segment, services, hours) SELECT id, 'services', 'Clínica de estética', 'Limpeza de pele R$ 180', 'Seg a sex, 9h às 18h' FROM c)
           INSERT INTO users (id, company_id, email, name, password_hash, role)
           SELECT gen_random_uuid(), c.id, '${email}', 'Karen', u.password_hash, 'admin' FROM c, users u WHERE u.email = 'ana@demo.local'
           RETURNING company_id`).split('\n')[0]
  const waiting = () => dot.sql(`SELECT count(*) FROM practice_replies WHERE company_id = '${company}' AND status = 'pending'`)
  const button = name => dot.page.getByRole('button', { name, exact: true })

  await dot.login(email)
  await button('Chocar novo bot').first().click()
  await dot.button(/^Uma equipe/).click()
  await dot.page.getByRole('textbox', { name: 'Nome do espaço' }).fill('Atendimento')
  await button('Continuar').click()
  const cards = dot.page.getByRole('group', { name: 'Ficha da equipe' })
  await cards.locator('[aria-pressed=true]', { hasText: 'Nova ficha da empresa' }).waitFor()
  await dot.page.waitForTimeout(400)
  await dot.shot('ficha-nova-e-o-padrao')
  await cards.getByRole('button', { name: new RegExp(`Clínica ${tag}`) }).click()
  await button('Continuar').click()
  await dot.page.getByRole('textbox', { name: 'Trabalho da equipe' }).fill('Atender clientes no WhatsApp')
  await button('Montar equipe').click()
  await dot.button(/^Criar \d bots?$/).click()
  await dot.page.getByRole('region', { name: /^Conversa com/ }).waitFor()
  await dot.page.waitForTimeout(1500)
  dot.check(waiting() === '1', 'a equipe nova não trouxe a resposta de teste')
  dot.check(await dot.page.getByText('WhatsApp conectado').count() === 0, 'fala de WhatsApp conectado sem conexão')
  await dot.shot('chat-antes-de-conectar')

  // O cartão do bot leva à mesma resposta, sem criar outra.
  await button('Ver resposta').click()
  await dot.page.getByRole('heading', { name: 'Aprovações' }).first().waitFor()
  await dot.page.getByText(/limpeza de pele/i).first().waitFor()
  dot.check(waiting() === '1', 'criou dois treinos')
  await dot.page.waitForTimeout(400)
  await dot.shot('resposta-de-teste')
  await dot.button(/^Aprovar/).first().click()
  await dot.page.getByText(/Primeira resposta aprovada/).waitFor()
  await dot.shot('aprovada')
  dot.check(waiting() === '0', 'não aprovou')

  // Sem fila, dá para treinar de novo.
  await button('Treinar com um cliente de teste').click()
  await dot.page.getByText(/limpeza de pele/i).first().waitFor()

  // Integrações: canais e pagamentos aparecem na busca com o próximo passo.
  await dot.menu('Integrações')
  const search = dot.page.getByRole('searchbox', { name: 'Buscar ferramentas' })
  for (const [term, card, action] of [['whatsapp', 'WhatsApp', 'Conectar'], ['instagram', 'Instagram', 'Conectar'], ['asaas', 'Asaas', 'Em breve'], ['pagar.me', 'Pagar.me', 'Em breve']]) {
    await search.fill(term)
    await dot.page.locator('.tool-card', { hasText: card }).getByText(action, { exact: true }).waitFor()
    await dot.shot(`busca-${term.replace('.', '')}`)
  }
  await button('Ver Pagar.me').click()
  await dot.page.getByRole('dialog').getByText('Ainda não dá para conectar por aqui').waitFor()
  await dot.shot('pagarme')
  await button('Fechar').click()
}
