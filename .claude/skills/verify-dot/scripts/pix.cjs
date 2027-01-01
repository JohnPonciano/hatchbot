// Pix do pedido: o código aparece sozinho, o pagamento é percebido com a tela aberta e a Plataforma vê o banco.
// O C6 é simulado no banco de dados; o worker sem C6_ENV não mexe nas cobranças.
module.exports = async dot => {
  const tag = Date.now().toString(36)
  const email = `rosa-${tag}@demo.local`
  const code = '00020126580014br.gov.bcb.pix0136123e4567-e89b-12d3-a456-4266554400005204000053039865406149.005802BR5913ZaiZai6009SAO PAULO62070503***63041D3D'
  const state = value => dot.sql(`INSERT INTO platform_settings (key, value) VALUES ('pix_bank', '${JSON.stringify(value)}')
    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = clock_timestamp()`)
  const company = dot.sql(`WITH c AS (INSERT INTO companies (id, name, allow_external_ai, is_demo, plan_status, trial_ends_at)
             VALUES (gen_random_uuid(), 'Loja ${tag}', true, true, 'trial', now() + interval '2 days') RETURNING id)
           INSERT INTO users (id, company_id, email, name, password_hash, role)
           SELECT gen_random_uuid(), c.id, '${email}', 'Rosa', u.password_hash, 'admin' FROM c, users u WHERE u.email = 'ana@demo.local'
           RETURNING company_id`).split('\n')[0]
  const charge = (kind, table) => dot.sql(`INSERT INTO pix_charges (txid, company_id, ${kind}, price_cents, status, code, checked_at, next_check_at)
    SELECT replace(gen_random_uuid()::text, '-', ''), company_id, id, price_cents, 'waiting', '${code}', now(), 'infinity'
    FROM ${table} WHERE company_id = '${company}' AND cancelled_at IS NULL AND paid_at IS NULL`)
  state({ env: 'producao', ok: true, error: '' })
  try {
    await dot.login(email)
    await dot.button(/Teste grátis/).click()
    await dot.button('Assinar Starter').click()
    await dot.page.getByRole('dialog').getByText('Pix, com o QR code').waitFor()
    await dot.button('Confirmar pedido').click()
    await dot.page.getByText('Gerando o seu Pix…').waitFor()
    // O banco falha e volta com a tela aberta: o código aparece sem reabrir a página.
    state({ env: 'producao', ok: false, error: 'sem resposta' })
    await dot.page.getByText('Recebemos o seu pedido').waitFor()
    state({ env: 'producao', ok: true, error: '' })
    charge('plan_order_id', 'plan_orders')
    await dot.page.getByRole('img', { name: 'QR code do Pix' }).waitFor()
    dot.check(await dot.page.getByRole('img', { name: 'QR code do Pix' }).evaluate(image => image.naturalWidth > 0), 'o QR code não carregou')
    await dot.shot('pedido')
    await dot.page.setViewportSize({ width: 390, height: 844 })
    await dot.page.waitForTimeout(400)
    await dot.page.getByRole('region', { name: 'Pagamento do plano' }).scrollIntoViewIfNeeded()
    await dot.shot('pedido-celular')
    dot.sql(`UPDATE pix_charges SET status = 'paid' WHERE company_id = '${company}'`)
    dot.sql(`UPDATE plan_orders SET paid_at = now() WHERE company_id = '${company}'`)
    dot.sql(`UPDATE companies SET plan = 'starter', plan_status = 'active', monthly_credits = 3000 WHERE id = '${company}'`)
    await dot.page.getByText('Pagamento confirmado: plano Starter').waitFor()
    await dot.page.evaluate(() => window.scrollTo(0, 0))
    await dot.shot('pago-celular')
    await dot.page.getByRole('status').getByRole('button', { name: 'Continuar', exact: true }).click()
    await dot.page.setViewportSize({ width: 1280, height: 800 })
    await dot.page.locator('button.rail-user').waitFor()

    dot.sql(`INSERT INTO credit_packs (company_id, sku, credits, price_cents) VALUES ('${company}', 'p5k', 5000, 14900)`)
    charge('pack_id', 'credit_packs')
    await dot.menu('Uso e limites')
    await dot.page.getByRole('img', { name: 'QR code do Pix' }).scrollIntoViewIfNeeded()
    await dot.shot('creditos')

    dot.sql(`UPDATE pix_charges SET status = 'review', note = 'Entrou R$ 1,00, diferente do pedido.' WHERE company_id = '${company}' AND pack_id IS NOT NULL`)
    state({ env: 'producao', ok: false, error: 'Não consegui entrar no C6: o C6 respondeu 401.' })
    await dot.page.context().clearCookies()
    await dot.login()
    await dot.menu('Plataforma')
    await dot.page.getByRole('tab', { name: 'Pedidos' }).click()
    await dot.page.getByText('o C6 respondeu 401').waitFor()
    await dot.shot('plataforma')
    await dot.page.locator('li').filter({ hasText: 'diferente do pedido' }).filter({ hasText: tag }).getByRole('button', { name: 'Já resolvi' }).click()
    await dot.page.getByText('Pix resolvido.').waitFor()
  } finally {
    dot.sql(`DELETE FROM platform_settings WHERE key = 'pix_bank'`)
  }
}
