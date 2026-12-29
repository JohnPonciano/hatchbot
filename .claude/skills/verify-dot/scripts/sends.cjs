// O registro de envios: a pessoa aprova na tela, a tarefa roda e o resultado aparece, mesmo quando não dá certo.
// Aqui não há conta do WhatsApp: o envio falha de verdade, e a tela precisa dizer isso. O envio que chega ao
// cliente está em docs/whatsapp-teste-real.md.
module.exports = async dot => {
  const tag = Date.now().toString(36)
  const email = `iara-${tag}@demo.local`
  dot.sql(`WITH c AS (INSERT INTO companies (id, name, allow_external_ai, is_demo) VALUES (gen_random_uuid(), 'Loja ${tag}', true, true) RETURNING id)
           INSERT INTO users (id, company_id, email, name, password_hash, role)
           SELECT gen_random_uuid(), c.id, '${email}', 'Iara', u.password_hash, 'admin' FROM c, users u WHERE u.email = 'ana@demo.local'`)
  await dot.login(email)
  await dot.hatch('Lia')
  await dot.send('Oi')
  await dot.log.locator('.message.assistant').first().waitFor()
  dot.sql(`WITH c AS (SELECT c.id, c.bot_id FROM conversations c JOIN users u ON u.id = c.user_id WHERE u.email = '${email}' AND c.bot_id IS NOT NULL),
             p AS (SELECT gen_random_uuid() AS id, jsonb_build_object('need', 'permission', 'bot_id', c.bot_id, 'bot_name', 'Lia', 'site', 'web.whatsapp.com', 'single', true,
               'step', 'Enviar para João Lima no WhatsApp', 'draft', 'Oi, João! Seu pedido saiu para entrega.', 'goal', 'Avisar o João') AS data FROM c),
             m AS (INSERT INTO messages (conversation_id, role, content, kind, payload)
               SELECT c.id, 'assistant', 'Posso enviar?', 'approval', p.data || jsonb_build_object('action', 'browse_permission', 'status', 'pending') FROM c, p RETURNING id, conversation_id)
           INSERT INTO approvals (id, conversation_id, message_id, action, payload)
           SELECT p.id, m.conversation_id, m.id, 'browse_permission', p.data || '{"resume":{"field":"WhatsApp: João Lima","browse_checkpoint":{"thought":1,"spent":"0","notes":[],"acted":[],"sent":[],"pages":[],"steps":[],"url":"https://web.whatsapp.com/"}}}' FROM m, p`)
  await dot.page.setViewportSize({ width: 390, height: 844 })
  await dot.button('Abrir bots e atalhos').click()
  await dot.menu('Aprovações')
  await dot.page.locator('.approval-item', { hasText: 'João' }).getByRole('button', { name: 'Aprovar' }).click()
  const log = dot.page.getByRole('region', { name: 'Mensagens enviadas' })
  await log.getByText('João Lima').waitFor()
  await log.getByText(/^Não enviada/).waitFor({ timeout: 90000 })
  await log.locator('summary').first().click()
  await log.getByText(/aprovada por Iara/).waitFor()
  await dot.page.waitForTimeout(400)
  await dot.shot('nao-enviada')
  dot.check(dot.sql(`SELECT s.status || ' ' || s.recipient FROM message_sends s JOIN users u ON u.id = s.user_id WHERE u.email = '${email}'`) === 'failed João Lima', 'o registro não bate com a tela')
}
