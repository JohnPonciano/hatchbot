// Metas, avisos e memória de outra IA: a meta só nasce do toque, o aviso diz por quê e a pessoa escolhe o que entra.
module.exports = async dot => {
  const page = dot.page
  await dot.login()
  const tag = Date.now().toString(36)
  const day = plus => new Date(Date.now() + plus * 86_400_000).toLocaleDateString('sv', { timeZone: 'America/Sao_Paulo' })
  const count = title => dot.sql(`SELECT count(*) FROM goals WHERE title = '${title}'`).trim()

  // O bot propõe no chat; a pessoa cria.
  await dot.send(`usa meta propor title=Vendas-${tag} target=30000 due=${day(20)} starts=${day(-10)} current=6000 unit=R$ next_step=Ligar`)
  const card = page.locator('.goal-proposal').filter({ hasText: `Vendas-${tag}` })
  await card.getByRole('button', { name: 'Criar meta' }).waitFor()
  dot.check(count(`Vendas-${tag}`) === '0', 'a meta nasceu antes do OK')
  await dot.shot('meta-proposta')
  await card.getByRole('button', { name: 'Criar meta' }).click()
  await card.getByText('Meta criada').waitFor()
  dot.check(count(`Vendas-${tag}`) === '1', 'o OK não criou a meta')

  await dot.menu('Metas')
  const goal = page.getByRole('listitem', { name: `Vendas-${tag}` })
  await goal.getByText('Atrasada').waitFor()
  await goal.getByText('R$ 6.000').waitFor()
  await dot.shot('metas')
  await goal.getByRole('button', { name: 'Atualizar número' }).click()
  await page.getByLabel('Número de hoje').fill('30.000')
  await page.getByRole('button', { name: 'Salvar número' }).click()
  await goal.getByText('Alcançada').waitFor()

  await page.getByRole('button', { name: 'Nova meta' }).click()
  await page.getByLabel('O que você quer alcançar').fill(`Avaliações ${tag}`)
  await page.getByLabel('Alvo').fill('20')
  await page.getByLabel('Medida').fill('avaliações')
  await page.getByLabel('Até', { exact: true }).fill(day(30))
  await dot.shot('meta-nova')
  await page.getByRole('dialog').getByRole('button', { name: 'Criar meta' }).click()
  const manual = page.getByRole('listitem', { name: `Avaliações ${tag}` })
  await manual.getByText('Falta o número').waitFor()
  page.once('dialog', dialog => void dialog.accept())
  await manual.getByRole('button', { name: 'Apagar' }).click()
  await manual.waitFor({ state: 'detached' })

  // O aviso como o worker grava: a escolha do assunto e o limite por dia são dos testes do backend.
  dot.sql(`WITH m AS (INSERT INTO messages (conversation_id, role, content, bot_name, kind, payload)
    SELECT c.id, 'assistant', 'A meta “Vendas-${tag}” está R$ 9.000 atrás do ritmo.', 'ZaiZai', 'text',
      '{"action":"notice","status":"open","topic":"goal","why":"número de hoje, informado por você.","open":"goals","bot_id":null}'::jsonb
    FROM conversations c JOIN users u ON u.id = c.user_id WHERE u.email = 'ana@demo.local' AND c.bot_id IS NULL LIMIT 1
    RETURNING id, conversation_id)
    INSERT INTO notices (company_id, user_id, sent_on, topic, subject, message_id)
    SELECT c.company_id, c.user_id, '2000-01-01'::date + (random() * 9000)::int, 'goal', 'goal:${tag}', m.id FROM m JOIN conversations c ON c.id = m.conversation_id`)
  await page.goto(dot.base)
  const notice = page.locator('.notice-card').last()
  await notice.getByText('Por que avisei').waitFor()
  await dot.shot('aviso')
  await notice.getByRole('button', { name: 'Agora não' }).click()
  await notice.getByText('Não falo disso de novo').waitFor()
  dot.check(dot.sql(`SELECT dismissed_at IS NOT NULL FROM notices WHERE subject = 'goal:${tag}'`).trim() === 't', 'o adiamento não ficou')

  await dot.menu('Perfil')
  const settings = page.locator('.notice-settings')
  const waiting = settings.getByLabel('Cliente esperando resposta')
  await waiting.uncheck()
  await dot.shot('avisos-ajustes')
  await page.reload()
  await dot.menu('Perfil')
  dot.check(!await settings.getByLabel('Cliente esperando resposta').isChecked(), 'o ajuste do aviso não ficou salvo')
  await settings.getByLabel('Cliente esperando resposta').check()

  await page.getByRole('button', { name: 'Trazer de outra IA' }).click()
  await page.getByLabel('Cole a resposta dela aqui.').fill(`- O corte ${tag} custa R$ 60\n- A senha do wifi é banana\n- Prefere ${tag} respostas curtas`)
  await page.getByRole('button', { name: 'Conferir' }).click()
  await page.getByText('parece senha ou documento').waitFor()
  await page.getByLabel(`Prefere ${tag} respostas curtas`).uncheck()
  await dot.shot('memoria-de-outra-ia')
  await page.getByRole('button', { name: 'Guardar 1' }).click()
  await page.getByText('1 fato guardado').waitFor()
  dot.check(dot.sql(`SELECT count(*) FROM bot_memories WHERE content LIKE '%${tag}%'`).trim() === '1', 'entrou mais do que a pessoa marcou')
}
