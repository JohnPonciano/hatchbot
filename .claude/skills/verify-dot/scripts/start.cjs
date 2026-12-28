// O bot pede a configuração na conversa, e recebe senha e chave por cartões.
const unique = prefix => `${prefix}${Date.now().toString(36).slice(-5)}`

/** Cria o bot como a tela de criação faz e abre a conversa. */
async function born(dot, name, focus) {
  const status = await dot.page.evaluate(async bot => (await fetch('/api/bots?greet=true', {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Dot-Request': '1' }, body: JSON.stringify(bot),
  })).status, { name, focus, instructions: 'Ajude a equipe.' })
  dot.check(status === 201, `criar o bot respondeu ${status}`)
  await dot.page.reload()
  await open(dot, name)
}

async function open(dot, name) {
  await dot.page.getByRole('complementary', { name: 'Bots e atalhos' }).getByRole('button', { name: new RegExp(name) }).first().click()
  await dot.page.getByRole('region', { name: `Conversa com ${name}` }).waitFor()
}

module.exports = async dot => {
  const secret = unique('Senha-')
  const [lia, teo] = [unique('Lia'), unique('Teo')]
  await dot.login('bruno@demo.local')
  await born(dot, lia, 'messages')
  const card = dot.page.locator('.first-steps')
  await card.getByText('Conectar o WhatsApp').waitFor()
  await card.getByText('Preços e horários').waitFor()
  await dot.page.waitForTimeout(400)
  await dot.shot('primeiros-passos')
  await card.getByRole('button', { name: 'Conectar' }).click()
  await dot.page.getByRole('dialog').waitFor()
  await dot.shot('preparar-whatsapp')
  await dot.page.keyboard.press('Escape')
  const bot = `(SELECT id FROM bots WHERE name = '${lia}')`
  dot.sql(`INSERT INTO bot_connections (bot_id, app, status, next_check_at) VALUES (${bot}, 'whatsapp', 'connected', 'infinity')`)

  // Um site pediu login no meio da tarefa.
  dot.sql(`WITH c AS (SELECT id FROM conversations WHERE bot_id = ${bot}),
      p AS (SELECT gen_random_uuid() AS id, jsonb_build_object('need', 'login', 'form', true, 'bot_id', ${bot}, 'bot_name', '${lia}',
        'site', 'loja.example', 'goal', 'Ver os pedidos') AS data),
      m AS (INSERT INTO messages (conversation_id, role, content, kind, payload)
        SELECT c.id, 'assistant', 'Entre na sua conta em loja.example para eu continuar.', 'approval',
          p.data || '{"action":"browse_permission","status":"review"}' FROM c, p RETURNING id, conversation_id)
    INSERT INTO approvals (id, conversation_id, message_id, action, payload)
    SELECT p.id, m.conversation_id, m.id, 'browse_permission',
      p.data || '{"resume":{"browse_checkpoint":{"steps":[],"pages":[],"spent":"0"}}}' FROM m, p`)
  await dot.page.reload()
  await open(dot, lia)
  await card.locator('.done', { hasText: 'Conectar o WhatsApp' }).getByLabel('Feito').waitFor()
  await dot.page.getByLabel('E-mail ou usuário').fill('ana@loja.example')
  await dot.page.getByLabel('Senha').fill(secret)
  await dot.page.waitForTimeout(400)
  await dot.shot('cartao-de-login')
  await dot.page.setViewportSize({ width: 390, height: 844 })
  await dot.page.waitForTimeout(400)
  await dot.shot('cartao-de-login-celular')
  await dot.page.setViewportSize({ width: 1280, height: 850 })
  await dot.button('Entrar e continuar').click()
  await dot.log.getByText('Preenchi o login. Pode continuar.').waitFor()
  dot.check(!(await dot.log.innerText()).includes(secret), 'a senha apareceu na conversa')
  dot.check(dot.sql(`SELECT count(*) FROM site_logins WHERE bot_id = ${bot} AND encrypted_password NOT LIKE '%${secret}%'`) === '1', 'o login não foi guardado')
  dot.check(dot.sql(`SELECT count(*) FROM messages m JOIN conversations c ON c.id = m.conversation_id WHERE c.bot_id = ${bot} AND m::text LIKE '%${secret}%'`) === '0', 'a senha foi para as mensagens')

  // O mesmo caminho por Integrações.
  await dot.menu('Integrações')
  const apps = dot.page.locator('.tool-group', { hasText: 'Conversas com clientes' })
  await apps.getByText(lia).waitFor()
  await dot.page.waitForTimeout(400)
  await dot.shot('integracoes')
  await dot.button('Conectar Instagram').click()
  await dot.page.getByRole('dialog', { name: 'Qual bot vai usar: Instagram?' }).getByRole('button', { name: lia }).waitFor()
  await dot.page.waitForTimeout(300)
  await dot.shot('qual-bot')
  await dot.page.keyboard.press('Escape')

  await born(dot, teo, 'schedule')
  await card.getByRole('button', { name: 'Calendly' }).waitFor()
  await card.getByRole('button', { name: 'Cal.com' }).waitFor()
  await dot.page.waitForTimeout(400)
  await dot.shot('agenda')

  // Configurações: onde os logins guardados aparecem e podem ser apagados.
  await open(dot, lia)
  await dot.page.getByTitle('Configurações do bot').click()
  await dot.page.getByRole('button', { name: 'Ferramentas', exact: true }).click()
  const remove = dot.button('Apagar login de loja.example')
  await remove.scrollIntoViewIfNeeded()
  await dot.shot('logins-guardados')
  dot.page.once('dialog', dialog => dialog.accept())
  await remove.click()
  await dot.page.getByText('Nenhum ainda.').waitFor()
  dot.check(dot.sql(`SELECT count(*) FROM site_logins WHERE bot_id = ${bot}`) === '0', 'o login continuou guardado')
}
