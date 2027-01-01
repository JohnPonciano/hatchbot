#!/usr/bin/env node
/* Usa o Dot pela interface, como uma pessoa, e guarda evidências em .verify/<jornada>/.

   drive.cjs all                     todas as jornadas, em paralelo
   drive.cjs login bot               só as indicadas
   drive.cjs run caminho/passos.cjs  um roteiro seu: module.exports = async (dot) => { ... }
*/
const { arrive, companyStep, needsName, confirmCard, shopCards, testCustomer, secondCard } = require('./arrive.cjs')
const { chromium } = require('playwright')
const { execFileSync } = require('node:child_process')
const { mkdirSync, rmSync, writeFileSync } = require('node:fs')
const { basename, join, resolve } = require('node:path')

const repo = resolve(__dirname, '../../../..')
const slot = Number(process.env.DOT_SLOT ?? 0)
const base = `http://127.0.0.1:${18100 + slot}`
const TIMEOUT = 10_000

function check(condition, message) {
  if (!condition) throw new Error(message)
}

function sql(query) {
  return execFileSync('psql', [
    '-h', '127.0.0.1', '-p', String(18432 + slot), '-U', 'dot', '-d', 'dot', '-tAc', query,
  ], { encoding: 'utf8' }).trim()
}

async function session(context, name) {
  const folder = join(repo, '.verify', name)
  rmSync(folder, { recursive: true, force: true })
  mkdirSync(folder, { recursive: true })
  const page = await context.newPage()
  page.setDefaultTimeout(TIMEOUT)
  const faults = []
  page.on('pageerror', error => faults.push(`erro de JavaScript: ${error.message}`))
  page.on('response', response => {
    if (response.status() >= 500) faults.push(`HTTP ${response.status()} em ${new URL(response.url()).pathname}`)
  })
  const button = label => page.getByRole('button', { name: label })
  const log = page.getByRole('log', { name: 'Histórico da conversa' })
  let shots = 0
  const dot = {
    base, page, button, check, faults, folder, log, sql,
    async shot(label) {
      const file = join(folder, `${++shots}-${label}`)
      await page.screenshot({ path: `${file}.png` })
      writeFileSync(`${file}.aria.txt`, await page.locator('body').ariaSnapshot())
    },
    async login(email = 'ana@demo.local', password = 'dot-demo-local') {
      await page.goto(base)
      await page.getByRole('textbox', { name: 'E-mail' }).fill(email)
      await page.getByRole('textbox', { name: 'Senha' }).fill(password)
      await button('Entrar no ZaiZai').click()
      await arrive(page)
      await page.getByRole('complementary', { name: 'Bots e atalhos' }).waitFor()
    },
    async send(text) {
      await page.getByRole('textbox', { name: 'Mensagem' }).fill(text)
      await button('Enviar mensagem').click()
      await log.getByText(text).last().waitFor()
    },
    async menu(name) {
      await page.locator('button.rail-user').click()
      await page.getByRole('menuitem', { name }).click()
    },
    async hatch(name) {
      await button('Chocar novo bot').click()
      const field = page.getByRole('textbox', { name: 'Nome do bot' })
      await button(/^Um bot/).click()
      await field.or(button('Começar')).waitFor()
      if (!await field.isVisible()) await button('Começar').click()
      await field.fill(name)
      await button('Continuar').click()
      await button(/^Pesquisa/).click()
      await button('Continuar').click()
      await button('Tudo pronto').click()
      await button('Chocar o ovo').click()
      await button('Ficou ótimo').click()
      await button(`Conversar com ${name}`).click()
      await page.getByRole('region', { name: `Conversa com ${name}` }).waitFor()
    },
  }
  return dot
}

const unique = prefix => `${prefix}${Date.now().toString(36).slice(-5)}`

const journeys = { pix: require('./pix.cjs'), offer: require('./offer.cjs'), vault: require('./vault.cjs'), visual: require('./visual.cjs'), newspace: require('./newspace.cjs'), sends: require('./sends.cjs'), start: require('./start.cjs'), keyboard: require('./keyboard.cjs'), plans: require('./plans.cjs'), practice: require('./practice.cjs'), skills: require('./skills.cjs'), memory: require('./memory.cjs'), goals: require('./goals.cjs'), customers: require('./customers.cjs'),
  async login(dot) {
    await dot.page.goto(dot.base)
    await dot.page.getByRole('textbox', { name: 'E-mail' }).fill('bruno@demo.local')
    await dot.page.getByRole('textbox', { name: 'Senha' }).fill('senha-errada')
    await dot.button('Entrar no ZaiZai').click()
    await dot.page.locator('form.login-form [role=alert]').waitFor()
    await dot.shot('recusado')
    await dot.login('bruno@demo.local')
    await dot.shot('entrou')
    const session = (await dot.page.context().cookies()).find(cookie => cookie.name === 'dot_session')
    dot.check(session.expires - Date.now() / 1000 > 29 * 86_400, 'a sessão dura menos de 30 dias')
    await dot.menu('Sair')
    await dot.page.getByRole('heading', { name: 'Entre no seu espaço' }).waitFor()
    await dot.page.reload()
    await dot.page.getByRole('heading', { name: 'Entre no seu espaço' }).waitFor()
    await dot.shot('saiu')
  },

  async chat(dot) {
    await dot.login()
    await dot.send('Tem lead de formulário que não chegou no CRM?')
    const table = dot.log.getByRole('table', { name: 'Leads fora do CRM' }).last()
    await table.waitFor()
    const text = await table.innerText()
    dot.check(text.includes('FORM-102') && text.includes('FORM-103'), `leads errados: ${text}`)
    dot.check(!text.includes('FORM-101'), 'FORM-101 já está no CRM e não deveria aparecer')
    dot.check(!text.includes('FORM-2'), 'apareceu lead de outra empresa')
    await dot.page.reload()
    await dot.log.getByRole('table', { name: 'Leads fora do CRM' }).last().waitFor()
    await dot.shot('persistiu')
  },

  async welcome(dot) {
    // Empresa nova, com uma administradora que ainda não tem nada.
    const email = `${unique('nova').toLowerCase()}@demo.local`
    dot.sql(`WITH c AS (INSERT INTO companies (id, name, allow_external_ai, is_demo)
               VALUES (gen_random_uuid(), 'Clínica Nova', true, true) RETURNING id)
             INSERT INTO users (id, company_id, email, name, password_hash, role)
             SELECT gen_random_uuid(), c.id, '${email}', 'Rosa', u.password_hash, 'admin' FROM c, users u WHERE u.email = 'ana@demo.local' LIMIT 1`)
    await dot.page.goto(dot.base)
    await dot.page.getByRole('textbox', { name: 'E-mail' }).fill(email)
    await dot.page.getByRole('textbox', { name: 'Senha' }).fill('dot-demo-local')
    // O Google só aparece com o login configurado no servidor.
    await dot.page.route('**/api/plugins/google', async route => { const got = await route.fetch(); await route.fulfill({ response: got, json: { ...await got.json(), configured: true } }) })
    await dot.button('Entrar no ZaiZai').click()
    await dot.button('Começar').waitFor()
    await dot.shot('chegada')
    await dot.button('Começar').click()
    await needsName(dot)
    await dot.page.getByRole('textbox', { name: /Com as suas palavras/ })
      .fill('Somos uma clínica de estética no centro.\nLimpeza de pele R$ 180\nPeeling R$ 250\nSeg a sex, 9h às 18h')
    await dot.shot('empresa')
    await dot.button('Preencher ficha').click()
    await confirmCard(dot)
    await dot.button('Está certo').click()
    await dot.page.getByRole('group', { name: 'Bots da equipe' }).waitFor()
    await dot.shot('equipe')
    await dot.button('Criar 3 bots').click()
    await testCustomer(dot)
    await dot.page.getByRole('textbox', { name: 'Mensagem do cliente' }).fill('Oi! Quanto custa o peeling?')
    await dot.button('Ver resposta').click()
    const draft = dot.page.getByRole('textbox', { name: /Resposta de Lia/ })
    await draft.waitFor()
    dot.check((await draft.inputValue()).includes('R$ 250'), 'a resposta não usou o preço da ficha')
    await dot.shot('resposta')
    await dot.button('Aprovar').click()
    await dot.button('Conversar com Lia').waitFor()
    for (const name of [/Google Agenda/, /Calendly/, /Cal\.com/]) await dot.page.getByRole('button', { name }).waitFor()
    await dot.page.waitForTimeout(400)
    await dot.shot('conectar')
    // O login sai do ZaiZai e volta em Integrações, na agenda escolhida.
    await dot.page.route('**/api/plugins/apps/calendly/connect', route => route.fulfill({ json: { url: `${dot.base}/?plugins=connected&app=calendly` } }))
    await dot.page.getByRole('button', { name: /Calendly/ }).click()
    await dot.page.getByRole('dialog', { name: 'Calendly' }).waitFor()
    await dot.page.goto(dot.base)
    await dot.button('Entendi').click()
    await dot.button('Lia').first().click()
    await dot.log.getByText('R$ 250').waitFor()
    await dot.page.reload()
    await dot.button('Chocar novo bot').waitFor()
    dot.check(dot.sql(`SELECT count(*) FROM bots b JOIN users u ON u.id = b.user_id WHERE u.email = '${email}'`) === '3', 'a equipe não foi salva')
    await dot.shot('pronto')
  },

  async services(dot) {
    // Presta serviços: a ficha pergunta outras coisas e a equipe acompanha orçamentos e serviços.
    const tag = unique('serv').toLowerCase()
    const email = `${tag}@demo.local`
    dot.sql(`WITH c AS (INSERT INTO companies (id, name, allow_external_ai, is_demo)
               VALUES (gen_random_uuid(), '${tag}', true, true) RETURNING id)
             INSERT INTO users (id, company_id, email, name, password_hash, role)
             SELECT gen_random_uuid(), c.id, '${email}', 'Rosa', u.password_hash, 'admin' FROM c, users u WHERE u.email = 'ana@demo.local' LIMIT 1`)
    await dot.page.goto(dot.base)
    await dot.page.getByRole('textbox', { name: 'E-mail' }).fill(email)
    await dot.page.getByRole('textbox', { name: 'Senha' }).fill('dot-demo-local')
    await dot.button('Entrar no ZaiZai').click()
    await dot.button('Começar').click()
    await dot.page.getByText('Serviços', { exact: true }).click()
    await dot.page.waitForTimeout(400)
    await dot.shot('empresa')
    await dot.page.getByRole('textbox', { name: /Com as suas palavras/ }).fill('Instalamos ar-condicionado.\nLimpeza de split R$ 180')
    await dot.button('Preencher ficha').click()
    await dot.button('Corrigir ou completar').click()
    await dot.page.getByRole('textbox', { name: /Ramo/ }).fill('Ar-condicionado'); await dot.page.getByRole('textbox', { name: 'Horário de atendimento' }).fill('Seg a sáb, 9h às 18h'); await dot.page.getByText('Mais detalhes').click()
    await dot.page.getByRole('textbox', { name: /Onde atende e pagamento/ }).fill('Até 20 km. Pix ou cartão.')
    await dot.page.waitForTimeout(400)
    await dot.shot('ficha')
    await dot.button('Está certo').click()
    const group = dot.page.getByRole('group', { name: 'Bots da equipe' })
    await group.getByText('Orçamentos', { exact: true }).waitFor()
    await group.getByText('Serviços em andamento', { exact: true }).waitFor()
    await dot.page.waitForTimeout(400)
    await dot.shot('equipe')
    await dot.button('Criar 3 bots').click()
    await dot.page.getByRole('textbox', { name: 'Mensagem do cliente' }).fill('Quanto custa a limpeza?')
    await dot.button('Ver resposta').click()
    await dot.button('Aprovar').click()
    await dot.button('Conversar com Lia').click()
    await dot.log.getByText('R$ 180').waitFor()
    dot.check(dot.sql(`SELECT p.sells FROM company_profiles p JOIN companies c ON c.id = p.company_id WHERE c.name = '${tag}'`) === 'services', 'a ficha não guardou o que a empresa vende')
    dot.check(dot.sql(`SELECT count(*) FROM bots b JOIN users u ON u.id = b.user_id WHERE u.email = '${email}' AND b.instructions LIKE '%Só envie depois que eu aprovar.%'`) === '3', 'faltou texto de serviços')

    // Celular: a mesma ficha, na administração.
    await dot.page.setViewportSize({ width: 390, height: 844 })
    await dot.button('Abrir bots e atalhos').click()
    await dot.menu('Empresa')
    await dot.button(`Editar ficha ${tag}`).click()
    await dot.page.getByText('Os dois', { exact: true }).click()
    await dot.page.getByRole('textbox', { name: /Entrega, pagamento e trocas/ }).waitFor()
    await dot.page.getByRole('group', { name: 'O que a empresa vende?' }).scrollIntoViewIfNeeded()
    await dot.page.waitForTimeout(400)
    await dot.shot('celular')
    await dot.button('Abrir bots e atalhos').click()
    await dot.menu('Hoje')
    await dot.page.getByText('resposta aprovada hoje').waitFor()

    await require('./invited.cjs')(dot, tag, email)
  },

  async store(dot) {
    // Loja nova: equipe própria, nível Automático e o teto do Avançado.
    const tag = unique('loja').toLowerCase()
    const email = `${tag}@demo.local`
    const mine = field => dot.sql(`SELECT ${field} FROM bots b JOIN users u ON u.id = b.user_id WHERE u.email = '${email}'`)
    dot.sql(`WITH c AS (INSERT INTO companies (id, name, allow_external_ai, is_demo)
               VALUES (gen_random_uuid(), '${tag}', true, true) RETURNING id)
             INSERT INTO users (id, company_id, email, name, password_hash, role)
             SELECT gen_random_uuid(), c.id, '${email}', 'Rosa', u.password_hash, 'admin' FROM c, users u WHERE u.email = 'ana@demo.local' LIMIT 1`)
    await dot.page.goto(dot.base)
    await dot.page.getByRole('textbox', { name: 'E-mail' }).fill(email)
    await dot.page.getByRole('textbox', { name: 'Senha' }).fill('dot-demo-local')
    await dot.button('Entrar no ZaiZai').click()
    await dot.button('Começar').click()
    await dot.page.getByText('Produtos', { exact: true }).click()
    await dot.page.getByRole('textbox', { name: /Com as suas palavras/ }).fill('Vendemos vestidos pelo WhatsApp.\nVestido midi R$ 159')
    await dot.button('Preencher ficha').click()
    await dot.button('Corrigir ou completar').click()
    await dot.page.getByRole('textbox', { name: /Ramo/ }).fill('Moda feminina'); await dot.page.getByRole('textbox', { name: 'Horário de atendimento' }).fill('Seg a sáb, 9h às 18h')
    await dot.button('Está certo').click()
    await dot.page.getByRole('group', { name: 'Bots da equipe' }).getByText('Bia').waitFor()
    await dot.shot('equipe')
    await dot.button('Criar 3 bots').click()
    await dot.page.getByRole('textbox', { name: 'Mensagem do cliente' }).waitFor()
    dot.check(mine("string_agg(b.name, ',' ORDER BY b.name) FILTER (WHERE b.default_plugins = '{whatsapp}')") === 'Lia', 'só a Lia deveria começar no WhatsApp')
    dot.check(mine("count(*) FILTER (WHERE b.instructions LIKE '%Só envie depois que eu aprovar.%' AND b.model_tier = 'auto')") === '3', 'faltou texto da loja ou nível Automático')
    await dot.page.getByRole('textbox', { name: 'Mensagem do cliente' }).fill('Oi, quanto tá o midi?')
    await dot.button('Ver resposta').click()
    await dot.button('Aprovar').click()
    await dot.button('Conversar com Lia').click()
    await dot.log.getByText('R$ 159').waitFor()
    await dot.send('oi')
    const tier = () => dot.sql(`SELECT tier FROM credit_ledger l JOIN users u ON u.id = l.user_id WHERE u.email = '${email}' AND kind = 'reply' ORDER BY l.id DESC LIMIT 1`)
    for (let i = 0; i < 50 && tier() !== 'rapido'; i++) await dot.page.waitForTimeout(100)
    dot.check(tier() === 'rapido', `o cumprimento usou ${tier()}`)
    const level = dot.page.getByRole('button', { name: /Automático/ }).first()
    await level.click()
    await dot.page.waitForTimeout(300)
    await dot.shot('niveis')
    await dot.page.keyboard.press('Escape')
    await shopCards(dot)
    await dot.menu('Uso e limites')
    await dot.page.getByText('respostas, mais ou menos').waitFor()
    await dot.page.getByText('Ver todos os limites').click()
    await dot.page.getByText('Avançado automático no mês').waitFor()
    await dot.shot('limites')
    await dot.button('Ajustar limites').click()
    const cap = dot.page.getByLabel(/Avançado automático \(% do mês\)/)
    await cap.fill('35')
    await dot.button('Salvar limites').click()
    const pct = () => dot.sql(`SELECT auto_advanced_pct FROM companies WHERE name = '${tag}'`)
    for (let i = 0; i < 30 && pct() !== '35'; i++) await dot.page.waitForTimeout(100)
    dot.check(pct() === '35', `o teto ficou em ${pct()}`)
  },

  async team(dot) {
    // O + cria uma equipe: primeiro em um espaço novo, depois mais um bot no espaço que já existe.
    const tag = unique('eq').toLowerCase()
    const email = `rosa-${tag}@demo.local`
    dot.sql(`WITH c AS (INSERT INTO companies (id, name, allow_external_ai, is_demo)
               VALUES (gen_random_uuid(), 'Loja ${tag}', true, true) RETURNING id)
             INSERT INTO users (id, company_id, email, name, password_hash, role)
             SELECT gen_random_uuid(), c.id, p.login || '-${tag}@demo.local', p.name, u.password_hash, p.role FROM c, users u,
               (VALUES ('rosa', 'Rosa', 'admin'), ('caio', 'Caio', 'member')) p (login, name, role) WHERE u.email = 'ana@demo.local'`)
    const count = what => dot.sql(`SELECT count(*) FROM ${what} JOIN companies c ON c.id = x.company_id WHERE c.name = 'Loja ${tag}'`)
    await dot.login(email) // a ficha volta a ficar vazia: aqui quem pede é a criação da equipe
    dot.sql(`DELETE FROM company_profiles p USING companies c WHERE c.id = p.company_id AND c.name = 'Loja ${tag}'`)
    await dot.button('Chocar novo bot').click()
    await dot.button(/^Uma equipe/).waitFor()
    await dot.page.waitForTimeout(400)
    await dot.shot('escolha')
    await dot.button(/^Uma equipe/).click()
    await dot.page.getByRole('textbox', { name: 'Nome do espaço' }).fill('Balcão')
    await dot.page.getByRole('checkbox', { name: /Caio/ }).check()
    await dot.page.waitForTimeout(400)
    await dot.shot('espaco')
    await dot.button('Continuar').click()
    await companyStep(dot)
    await dot.button('Atender clientes no WhatsApp').click()
    await dot.button('Recuperar vendas paradas').click()
    await dot.page.waitForTimeout(400)
    await dot.shot('trabalho')
    await dot.button('Montar equipe').click()
    await dot.page.getByRole('group', { name: 'Bots da equipe' }).getByText('Téo').waitFor()
    await dot.page.waitForTimeout(400)
    await dot.shot('equipe')
    dot.check(count('team_spaces x') === '0' && count('bots x') === '0', 'criou algo antes do último passo')
    await dot.button('Criar 2 bots').click()
    await dot.page.getByRole('region', { name: 'Conversa com Lia' }).waitFor()
    await dot.log.getByText('Tudo pronto por aqui!').waitFor()
    await dot.page.locator('button.rail-user', { hasText: 'Balcão' }).waitFor()
    await dot.page.waitForTimeout(400)
    await dot.shot('pronta')
    dot.check(count('team_spaces x') === '1' && count('bots x') === '2', 'o espaço ou os bots não foram salvos')

    // Celular, no espaço já aberto.
    await dot.page.setViewportSize({ width: 390, height: 844 })
    await dot.button('Abrir bots e atalhos').click()
    await dot.button('Chocar novo bot').click()
    await dot.button(/^Uma equipe/).click()
    await dot.button(/^Balcão/).click()
    await dot.page.waitForTimeout(400)
    await dot.shot('celular-espaco')
    await dot.button('Continuar').click()
    await dot.page.getByRole('textbox', { name: 'Trabalho da equipe' }).fill('Organizar as contas a pagar')
    await dot.button('Montar equipe').click()
    await dot.button('Criar 1 bot').click()
    await dot.page.getByRole('region', { name: 'Conversa com Nina' }).waitFor()
    await dot.log.getByText('Organizar as contas a pagar').waitFor()
    dot.check(count('team_spaces x') === '1' && count('bots x') === '3', 'a equipe não foi para o espaço existente')
    await secondCard(dot, `Loja ${tag}`)
  },

  async spaces(dot) {
    // Duas pessoas da mesma empresa: Rosa cria o espaço, Caio entra em outro navegador.
    const tag = unique('esp').toLowerCase()
    dot.sql(`WITH c AS (INSERT INTO companies (id, name, allow_external_ai, is_demo)
               VALUES (gen_random_uuid(), 'Loja ${tag}', true, true) RETURNING id)
             INSERT INTO users (id, company_id, email, name, password_hash, role)
             SELECT gen_random_uuid(), c.id, p.login || '-${tag}@demo.local', p.name, u.password_hash, p.role FROM c, users u,
               (VALUES ('rosa', 'Rosa', 'admin'), ('caio', 'Caio', 'member')) p (login, name, role) WHERE u.email = 'ana@demo.local'`)
    await dot.login(`rosa-${tag}@demo.local`)
    await dot.hatch('Lia')
    await dot.send('Oi, só eu leio isto')
    await dot.log.getByText('Aqui é Lia').or(dot.log.locator('.message.assistant')).first().waitFor()
    await dot.menu('Novidades')
    await dot.page.waitForTimeout(400)
    await dot.shot('novidades')
    await dot.button('Criar um espaço').click()
    await dot.button('Novo espaço').click()
    await dot.page.getByRole('textbox', { name: 'Nome' }).fill('Atendimento')
    await dot.page.getByRole('checkbox', { name: /Caio/ }).check()
    await dot.shot('novo-espaco')
    await dot.button('Criar e abrir').click(); await dot.button('Escolher depois').click()
    await dot.page.locator('button.rail-user', { hasText: 'Atendimento' }).waitFor()
    dot.check(!(await dot.page.getByRole('list').getByRole('button', { name: /^Lia/ }).isVisible()), 'o bot pessoal apareceu no espaço')
    await dot.menu('Atendimento')
    await dot.page.getByRole('dialog').getByRole('button', { name: /Meus bots/ }).click()
    const lia = dot.page.getByRole('list').getByRole('button', { name: /Lia/ })
    await lia.click({ button: 'right' })
    await dot.page.getByRole('menuitem', { name: 'Levar para um espaço' }).click()
    await dot.page.getByRole('radio', { name: /Mover/ }).check()
    await dot.page.waitForTimeout(400)
    await dot.shot('mover')
    await dot.button('Mover bot').click()
    await dot.button('Abrir Atendimento').click()
    await dot.page.getByRole('list').getByRole('button', { name: /Lia/ }).waitFor()

    const other = await dot.page.context().browser().newContext({ viewport: { width: 390, height: 844 } })
    const phone = await other.newPage()
    await phone.goto(dot.base)
    await phone.getByRole('textbox', { name: 'E-mail' }).fill(`caio-${tag}@demo.local`)
    await phone.getByRole('textbox', { name: 'Senha' }).fill('dot-demo-local')
    await phone.getByRole('button', { name: 'Entrar no ZaiZai' }).click()
    await phone.getByRole('button', { name: 'Pular por agora' }).click()
    await phone.getByRole('button', { name: 'Abrir bots e atalhos' }).click()
    await phone.locator('button.rail-user').click()
    await phone.getByRole('menuitem', { name: 'Meus bots' }).click()
    await phone.waitForTimeout(500)
    await phone.screenshot({ path: `${dot.folder}/celular-espacos.png` })
    await phone.getByRole('dialog').getByRole('button', { name: /Atendimento/ }).click()
    await phone.locator('button.rail-user', { hasText: 'Atendimento' }).waitFor({ state: 'attached' })
    if (!(await phone.getByRole('list').getByRole('button', { name: /Lia/ }).isVisible())) {
      await phone.getByRole('button', { name: 'Abrir bots e atalhos' }).click()
    }
    await phone.getByRole('list').getByRole('button', { name: /Lia/ }).click()
    await phone.getByText('Oi, só eu leio isto').first().waitFor()
    await phone.getByRole('textbox', { name: 'Mensagem' }).fill('Caio aqui, cheguei')
    await phone.getByRole('button', { name: 'Enviar mensagem' }).click()
    await phone.waitForTimeout(1200)
    await phone.screenshot({ path: `${dot.folder}/celular-conversa.png` })
    await other.close()

    await dot.page.getByRole('list').getByRole('button', { name: /Lia/ }).click()
    await dot.log.getByText('Caio aqui, cheguei').first().waitFor()
    await dot.page.locator('.message-author', { hasText: 'Caio' }).waitFor()
    await dot.shot('conversa-da-equipe')
    dot.check(dot.sql(`SELECT count(*) FROM bots b JOIN team_spaces t ON t.owner_id = b.user_id JOIN companies c ON c.id = t.company_id WHERE c.name = 'Loja ${tag}'`) === '1', 'o bot não foi para o espaço')
  },

  async approvals(dot) {
    // Celular: quatro pedidos na fila, um de cada tipo, decididos sem abrir a conversa.
    const tag = unique('apr').toLowerCase()
    const email = `rosa-${tag}@demo.local`
    dot.sql(`WITH c AS (INSERT INTO companies (id, name, allow_external_ai, is_demo)
               VALUES (gen_random_uuid(), 'Loja ${tag}', true, true) RETURNING id)
             INSERT INTO users (id, company_id, email, name, password_hash, role)
             SELECT gen_random_uuid(), c.id, '${email}', 'Rosa', u.password_hash, 'admin' FROM c, users u WHERE u.email = 'ana@demo.local'`)
    await dot.page.context().grantPermissions(['clipboard-read', 'clipboard-write'])
    await dot.login(email)
    await dot.hatch('Lia')
    await dot.send('Oi')
    await dot.log.locator('.message.assistant').first().waitFor()
    await dot.send('Fica de olho nas notícias todo dia às 8h')
    await dot.log.getByText('Posso fazer isso sozinho').waitFor()
    const chat = `SELECT c.id FROM conversations c JOIN users u ON u.id = c.user_id WHERE u.email = '${email}' AND c.bot_id IS NOT NULL`
    const bot = dot.sql(`SELECT b.id FROM bots b JOIN users u ON u.id = b.user_id WHERE u.email = '${email}'`)
    const made = await dot.page.evaluate(async target => (await fetch('/api/chat/delegate', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Dot-Request': '1' }, body: JSON.stringify({ target_id: target, task: 'Separe os pedidos parados' }),
    })).status, bot)
    dot.check(made === 201, `a delegação respondeu ${made}`)
    dot.sql(`WITH w AS (INSERT INTO watches (conversation_id, source, what) SELECT id, 'inbox', 'Pedidos' FROM (${chat}) c RETURNING id)
             INSERT INTO watch_events (watch_id, external_id, sender, subject, summary, status, draft, received_at)
             SELECT id, '1', 'Maria', 'Orçamento de cortina', 'Pediu o preço ontem e ninguém respondeu.', 'urgent',
               'Oi, Maria! A cortina de 2 metros sai por R$ 320.', clock_timestamp() - interval '3 hours' FROM w`)
    dot.sql(`WITH p AS (SELECT gen_random_uuid() AS id, '{"need":"permission","bot_name":"Lia","site":"WhatsApp","step":"Escrevendo","draft":"Oi, João! Seu pedido saiu para entrega.","goal":"Responder quem perguntou da entrega"}'::jsonb AS data),
               m AS (INSERT INTO messages (conversation_id, role, content, kind, payload)
                 SELECT c.id, 'assistant', 'Posso enviar?', 'approval', p.data || jsonb_build_object('action', 'browse_permission', 'status', 'pending') FROM (${chat}) c, p RETURNING id, conversation_id)
             INSERT INTO approvals (id, conversation_id, message_id, action, payload)
             SELECT p.id, m.conversation_id, m.id, 'browse_permission', p.data || '{"resume":{}}' FROM m, p`)

    await dot.page.setViewportSize({ width: 390, height: 844 })
    await dot.button('Abrir bots e atalhos').click()
    await dot.page.getByLabel('4 esperando você').waitFor()
    await dot.page.waitForTimeout(400)
    await dot.shot('menu')
    await dot.menu('Aprovações')
    const card = text => dot.page.locator('.approval-item', { hasText: text })
    await card('Maria').waitFor()
    dot.check((await dot.page.locator('.approval-item').first().innerText()).includes('Maria'), 'quem espera há mais tempo não veio primeiro')
    await dot.page.waitForTimeout(400)
    await dot.shot('fila')
    await card('Maria').getByRole('button', { name: 'Editar' }).click()
    await dot.page.getByRole('textbox', { name: 'Texto de Lia' }).fill('Oi, Maria! Sai por R$ 320, com instalação.')
    // A fila atualiza a cada 4 s: o texto em edição não pode sumir.
    await dot.page.waitForTimeout(5000)
    await dot.shot('editando')
    await card('Maria').getByRole('button', { name: 'Copiar resposta' }).click()
    await dot.page.getByText('Resposta copiada').waitFor()
    dot.check((await dot.page.evaluate(() => navigator.clipboard.readText())).endsWith('com instalação.'), 'copiou o texto antigo')
    dot.check(dot.sql(`SELECT count(*) FROM approval_edits e JOIN users u ON u.id = e.decided_by WHERE u.email = '${email}'`) === '1', 'a edição não foi guardada')
    await card('João').getByRole('button', { name: 'Recusar' }).click()
    await card('João').waitFor({ state: 'detached' })
    await card('Fazer sozinho').scrollIntoViewIfNeeded()
    await dot.shot('rotina')
    await card('Fazer sozinho').getByRole('button', { name: 'Aprovar' }).click()
    await dot.page.getByText('Aprovado. Já está ligado.').waitFor()
    dot.check(dot.sql(`SELECT count(*) FROM routines r JOIN conversations c ON c.id = r.conversation_id JOIN users u ON u.id = c.user_id WHERE u.email = '${email}'`) === '1', 'a rotina não foi ligada')
    await card('Separe os pedidos').getByRole('button', { name: 'Aprovar' }).click()
    await dot.page.getByRole('heading', { name: 'Nada esperando você' }).waitFor()
    await dot.shot('vazia')
    dot.check(dot.sql(`SELECT string_agg(a.status, ',' ORDER BY a.status) FROM approvals a JOIN conversations c ON c.id = a.conversation_id JOIN users u ON u.id = c.user_id WHERE u.email = '${email}'`) === 'approved,rejected', 'as decisões não chegaram ao banco')
  },

  async today(dot) {
    // Loja com equipe pronta: abre no painel, conecta, cai e reconecta. A queda é simulada no banco.
    const tag = unique('hoje').toLowerCase()
    const email = `rosa-${tag}@demo.local`
    dot.sql(`WITH c AS (INSERT INTO companies (id, name, allow_external_ai, is_demo)
               VALUES (gen_random_uuid(), 'Loja ${tag}', true, true) RETURNING id)
             INSERT INTO users (id, company_id, email, name, password_hash, role)
             SELECT gen_random_uuid(), c.id, '${email}', 'Rosa', u.password_hash, 'admin' FROM c, users u WHERE u.email = 'ana@demo.local'`)
    await dot.login(email)
    const made = await dot.page.evaluate(async () => {
      const team = await (await fetch('/api/company/team')).json()
      return (await fetch('/api/company/team', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Dot-Request': '1' },
        body: JSON.stringify({ bots: team.slice(0, 3).map(item => item.bot) }) })).status
    })
    dot.check(made === 201, `a equipe respondeu ${made}`)
    await dot.page.reload()
    await dot.page.getByRole('heading', { name: 'Hoje' }).waitFor()
    await dot.page.getByText('Conecte o WhatsApp').waitFor()
    dot.check(!(await dot.page.getByText('no WhatsApp', { exact: false }).first().isVisible()), 'mostrou contagem sem fonte')
    await dot.shot('comeco')
    const lia = `(SELECT b.id FROM bots b JOIN users u ON u.id = b.user_id WHERE u.email = '${email}' AND b.name = 'Lia')`
    await dot.page.getByRole('listitem').filter({ hasText: 'Conecte o WhatsApp' }).getByRole('button', { name: 'Abrir' }).click()
    await dot.page.waitForTimeout(800)
    await dot.shot('navegador')
    dot.check(dot.sql(`SELECT status FROM bot_connections WHERE bot_id = ${lia}`) === 'new', 'não começou a acompanhar')
    dot.sql(`UPDATE bot_connections SET status = 'connected', waiting = 4, next_check_at = 'infinity' WHERE bot_id = ${lia}`)
    await dot.page.reload()
    await dot.page.getByText('conversas não lidas no WhatsApp').waitFor()
    await dot.shot('conectado')
    dot.sql(`UPDATE bot_connections SET status = 'needs_login', waiting = NULL, since = clock_timestamp(), alerted_for = NULL WHERE bot_id = ${lia}`)
    await dot.page.setViewportSize({ width: 390, height: 844 })
    await dot.button('Reconectar').waitFor()
    dot.check(!(await dot.page.getByText('conversas não lidas no WhatsApp').isVisible()), 'manteve a contagem de uma conta desconectada')
    await dot.page.waitForTimeout(400)
    await dot.shot('caiu-celular')
    await dot.button('Reconectar').scrollIntoViewIfNeeded()
    await dot.shot('caiu-conexao')
    await dot.button('Conferir agora').click()
    await dot.button('Conferindo…').or(dot.page.getByText('Desconectado desde')).first().waitFor()
  },

  async trial(dot) {
    // Empresa em teste: avisa no fim, vira modo leitura e volta quando a Plataforma libera.
    const tag = unique('teste').toLowerCase()
    const email = `rosa-${tag}@demo.local`
    const company = dot.sql(`WITH c AS (INSERT INTO companies (id, name, allow_external_ai, is_demo, plan_status, trial_ends_at, payment_link)
               VALUES (gen_random_uuid(), 'Loja ${tag}', true, true, 'trial', now() + interval '60 hours', '00020126PIXDEEXEMPLO') RETURNING id)
             INSERT INTO users (id, company_id, email, name, password_hash, role)
             SELECT gen_random_uuid(), c.id, '${email}', 'Rosa', u.password_hash, 'admin' FROM c, users u WHERE u.email = 'ana@demo.local'
             RETURNING company_id`).split('\n')[0]
    await dot.login(email)
    await dot.page.getByText('Seu teste acaba em 3 dias').waitFor()
    await dot.send('oi')
    await dot.shot('aviso')
    await dot.button('Continuar com o ZaiZai').click()
    dot.check(await dot.page.getByLabel('Pix copia e cola').inputValue() === '00020126PIXDEEXEMPLO', 'o Pix não apareceu')
    await dot.shot('pagar-antes')
    dot.sql(`UPDATE companies SET trial_ends_at = now() - interval '1 minute' WHERE id = '${company}'`)
    await dot.page.reload()
    await dot.page.getByRole('heading', { name: 'Seu teste acabou.' }).waitFor()
    await dot.page.setViewportSize({ width: 390, height: 844 })
    await dot.shot('acabou-celular')
    await dot.page.setViewportSize({ width: 1280, height: 800 })
    await dot.button('Ver minhas conversas').click()
    await dot.log.getByText('oi', { exact: true }).first().waitFor()
    await dot.page.getByText('Modo leitura').waitFor()
    await dot.page.getByRole('textbox', { name: 'Mensagem' }).fill('ainda funciona?')
    await dot.button('Enviar mensagem').click()
    await dot.page.getByText('O período de teste acabou').first().waitFor()
    dot.check(dot.sql(`SELECT count(*) FROM messages m JOIN conversations c ON c.id = m.conversation_id
      WHERE c.company_id = '${company}' AND m.content = 'ainda funciona?'`) === '0', 'gravou mensagem em modo leitura')
    await dot.shot('leitura')
    // Outra janela: a Plataforma confirma o pagamento.
    const support = await dot.page.context().browser().newContext({ viewport: { width: 1280, height: 900 } })
    const page = await support.newPage()
    page.setDefaultTimeout(TIMEOUT)
    await page.goto(dot.base)
    await page.getByRole('textbox', { name: 'E-mail' }).fill('ana@demo.local')
    await page.getByRole('textbox', { name: 'Senha' }).fill('dot-demo-local')
    await page.getByRole('button', { name: 'Entrar no ZaiZai' }).click()
    await arrive(page)
    await page.locator('button.rail-user').click()
    await page.getByRole('menuitem', { name: 'Plataforma' }).click()
    await page.getByRole('button', { name: 'Empresas' }).or(page.getByRole('tab', { name: 'Empresas' })).first().click()
    await page.getByRole('button', { name: `Loja ${tag}` }).click()
    const billing = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Teste e pagamento' }) }).last()
    await billing.getByLabel('Situação').selectOption('active')
    await billing.scrollIntoViewIfNeeded()
    await page.screenshot({ path: `${dot.folder}/plataforma.png` })
    await billing.getByRole('button', { name: 'Salvar teste e pagamento' }).click()
    await billing.getByText('Agora: ativa.').waitFor()
    await support.close()
    await dot.page.reload()
    await dot.send('voltou?')
    dot.check(!(await dot.page.getByText('Modo leitura').isVisible()), 'continuou em modo leitura')
    dot.check(dot.sql(`SELECT plan_status FROM companies WHERE id = '${company}'`) === 'active', 'a empresa não foi ativada')
  },

  async tasks(dot) {
    await dot.login('bruno@demo.local')
    const pending = () => Number(dot.sql(
      "SELECT count(*) FROM tasks t JOIN users u ON u.id = t.user_id WHERE u.email = 'bruno@demo.local' AND t.status = 'pending'",
    ))
    const before = pending()
    await dot.send('Me avisa em dois minutos se ainda tem lead faltando.')
    const approve = dot.log.getByRole('button', { name: 'Agendar', exact: true }).last()
    await approve.waitFor()
    await dot.shot('proposta')
    dot.check(pending() === before, 'a tarefa foi criada antes da confirmação')
    await approve.click()
    await dot.log.getByText('Agendamento confirmado').last().waitFor()
    dot.check(pending() === before + 1, 'a confirmação não criou a tarefa')
    await dot.menu('Tarefas')
    await dot.button('Cancelar tarefa').first().waitFor()
    await dot.shot('pendente')
    await dot.button('Cancelar tarefa').first().click()
    await dot.page.getByText('Cancelada').first().waitFor()
    dot.check(pending() === before, 'o cancelamento não chegou ao banco')
    await dot.shot('cancelada')
  },

  async bot(dot) {
    const name = unique('Bot')
    await dot.login()
    await dot.hatch(name)
    await dot.send('Oi, quem é você?')
    await dot.log.getByText(`Aqui é ${name}`).waitFor()
    await dot.page.reload()
    await dot.page.getByRole('list').getByRole('button', { name: new RegExp(`^(\\d+ novas )?${name}`) }).click()
    await dot.log.getByText(`Aqui é ${name}`).waitFor()
    await dot.shot('persistiu')
  },

  async settings(dot) {
    const name = unique('Cfg')
    const bot = field => dot.sql(`SELECT ${field} FROM bots WHERE name LIKE '${name}%'`)
    const saved = async (field, value) => {
      for (let i = 0; i < 30 && bot(field) !== value; i++) await dot.page.waitForTimeout(100)
      dot.check(bot(field) === value, `${field} ficou ${bot(field)}, esperava ${value}`)
    }
    const owner = "FROM users WHERE email = 'bruno@demo.local'"
    await dot.login('bruno@demo.local')
    await dot.hatch(name)
    dot.sql(`DELETE FROM mcp_servers WHERE app = 'notion' AND user_id IN (SELECT id ${owner})`)
    dot.sql(`INSERT INTO mcp_servers (company_id, user_id, name, url, app, tools)
      SELECT company_id, id, 'Notion', 'https://mcp.example.test/mcp', 'notion', '[]' ${owner}`)
    const panel = dot.page.getByRole('dialog', { name: `Configurações de ${name}` })
    const tab = label => panel.getByRole('button', { name: label, exact: true }).click()
    await dot.page.getByTitle('Configurações do bot').click()
    await panel.getByLabel('Nome', { exact: true }).fill(`${name} novo`)
    await tab('Instruções')
    await panel.getByText('Formal', { exact: true }).click()
    await dot.shot('mudancas')
    // Fechar com mudança pendente pergunta antes, e recusar mantém o que foi escrito.
    dot.page.once('dialog', dialog => dialog.dismiss())
    await panel.getByRole('button', { name: 'Fechar' }).click()
    await tab('Ferramentas')
    await panel.getByRole('checkbox', { name: `Permitir Notion para ${name}` }).check()
    await saved('(SELECT count(*) FROM bot_mcp_servers WHERE bot_id = bots.id)', '1')
    await dot.shot('ferramentas')
    await tab('Permissões')
    await panel.getByRole('checkbox', { name: /Usar o meu computador/ }).uncheck()
    await saved('computer_enabled', 'f')
    await panel.getByText('Faz e me avisa', { exact: true }).click()
    await saved('autonomy', 'notify')
    // O nível mais alto pergunta antes; recusar deixa como estava.
    dot.page.once('dialog', dialog => dialog.dismiss())
    await panel.getByText('Faz tudo', { exact: true }).click()
    dot.check(bot('autonomy') === 'notify', 'recusar a confirmação mudou o nível')
    dot.page.once('dialog', dialog => dialog.accept())
    await panel.getByText('Faz tudo', { exact: true }).click()
    await saved('autonomy', 'full')
    await dot.shot('permissoes')
    dot.check(bot('name') === name, 'o nome mudou antes de salvar')
    await panel.getByRole('button', { name: 'Salvar' }).click()
    await panel.waitFor({ state: 'hidden' })
    await saved('name', `${name} novo`)
    await saved('tone', 'formal')
  },

  async subagents(dot) {
    const name = unique('Sub')
    await dot.login()
    await dot.hatch(name)
    await dot.send('Use subagentes: preço do café em grão; preço do leite integral; preço do açúcar cristal')
    await dot.log.getByText('Dividi a pesquisa entre subagentes.').waitFor()
    const answer = dot.log.getByText('Juntei as partes:')
    await answer.waitFor()
    const text = await dot.log.innerText()
    for (const part of ['Parte 1', 'Parte 2', 'Parte 3']) dot.check(text.includes(part), `faltou a ${part}`)
    dot.check(!text.includes('não concluída'), 'uma parte falhou')
    await dot.page.reload()
    await dot.page.getByRole('list').getByRole('button', { name: new RegExp(`^${name}`) }).click()
    await answer.waitFor()
    await dot.shot('partes')
  },

  async files(dot) {
    await dot.login()
    await dot.page.locator('input[type=file]').last().setInputFiles({
      name: 'plano.md', mimeType: 'text/markdown', buffer: Buffer.from('# Plano\n\n- [x] Primeiro passo\n') })
    await dot.button('Visualizar plano.md').waitFor()
    await dot.send('Olha o plano')
    await dot.log.getByText('plano.md', { exact: true }).last().click()
    const panel = dot.page.getByRole('complementary', { name: 'Arquivo plano.md' })
    await panel.getByRole('heading', { name: 'Plano' }).waitFor()
    await dot.shot('visual')
    await panel.getByRole('button', { name: 'Código', exact: true }).click()
    await panel.getByText('# Plano').waitFor()
    await panel.getByRole('button', { name: 'Baixar arquivo' }).click()
    const [file] = await Promise.all([dot.page.waitForEvent('download'), dot.page.getByRole('menuitem', { name: /PDF/ }).click()])
    dot.check(file.suggestedFilename() === 'plano.pdf' && !(await file.failure()), 'não baixou em PDF')
    await dot.shot('codigo')
    await dot.page.keyboard.press('Escape')
    await panel.waitFor({ state: 'detached' })
  },

  async integrations(dot) {
    const name = unique('Int')
    const owner = "FROM users WHERE email = 'bruno@demo.local'"
    const linked = () => dot.sql(`SELECT count(*) FROM bot_mcp_servers b JOIN mcp_servers m ON m.id = b.server_id JOIN bots ON bots.id = b.bot_id WHERE m.app = 'notion' AND bots.name = '${name}'`)
    await dot.login('bruno@demo.local')
    await dot.hatch(name)
    dot.sql(`DELETE FROM mcp_servers WHERE app = 'notion' AND user_id IN (SELECT id ${owner})`)
    dot.sql(`INSERT INTO mcp_servers (company_id, user_id, name, url, app, tools)
      SELECT company_id, id, 'Notion', 'https://mcp.example.test/mcp', 'notion', '[]' ${owner}`)
    await dot.menu('Integrações')
    await dot.button('Ver Slack').click()
    await dot.page.getByRole('dialog').getByText('Ainda não disponível').waitFor()
    await dot.page.goto(`${dot.base}/?plugins=connected&app=notion`)
    const access = dot.page.getByRole('checkbox', { name: `Permitir Notion para ${name}` })
    await access.check()
    for (let i = 0; i < 20 && linked() !== '1'; i++) await dot.page.waitForTimeout(100)
    dot.check(linked() === '1', 'o bot não recebeu a ferramenta')
    await dot.shot('liberado')
    dot.page.once('dialog', dialog => dialog.accept())
    await dot.button('Desconectar').click()
    await dot.button('Conectar Notion').waitFor()
    dot.check(linked() === '0', 'a ferramenta continuou ligada')
    await dot.shot('desconectado')
  },

  async access(dot) {
    const name = unique('Ace')
    const user = "SELECT company_id, id FROM users WHERE email = 'bruno@demo.local'"
    await dot.login('bruno@demo.local')
    await dot.hatch(name)
    dot.sql(`DELETE FROM google_connections WHERE user_id IN (SELECT id FROM users WHERE email = 'bruno@demo.local')`)
    await dot.send('pedir acesso service=gmail why=e-mails')
    const connect = dot.log.getByRole('button', { name: 'Conectar e continuar' })
    await connect.waitFor()
    await dot.shot('pedido')

    // Sem conta conectada, o toque leva ao login do Google e o pedido continua aberto.
    await dot.page.route(/accounts\.google\.com/, route => route.fulfill({ contentType: 'text/html', body: 'Google' }))
    await connect.click()
    await dot.page.waitForURL(/accounts\.google\.com.*client_id=dot-verify/)
    dot.check(dot.sql('SELECT count(*) FROM google_oauth_states WHERE approval_id IS NOT NULL') !== '0', 'o login não ficou ligado ao cartão')

    // Com a conta conectada, o mesmo toque libera só este bot e a tarefa segue sozinha.
    dot.sql(`INSERT INTO google_connections (company_id, user_id, email, access_token, refresh_token, expires_at, scopes)
      SELECT u.company_id, u.id, 'bruno@example.test', 'x', 'x', now() + interval '1 hour',
             'https://www.googleapis.com/auth/gmail.modify https://www.googleapis.com/auth/gmail.compose' FROM (${user}) u`)
    await dot.page.goto(dot.base)
    // Com um pedido aberto, o nome do botão começa por "Precisa de você".
    await dot.page.getByRole('list').getByRole('button', { name: new RegExp(name) }).click()
    await connect.click()
    await dot.log.getByText('Liberei o Gmail. Pode continuar.').waitFor()
    await dot.log.getByText('Liberado', { exact: true }).waitFor()
    for (let i = 0; i < 40 && dot.sql(`SELECT state FROM agent_jobs WHERE bot_name = '${name}'`) !== 'finished'; i++) {
      await dot.page.waitForTimeout(250)
    }
    dot.check(dot.sql(`SELECT state FROM agent_jobs WHERE bot_name = '${name}'`) === 'finished', 'a tarefa não continuou')
    dot.check(dot.sql(`SELECT count(*) FROM google_bot_access a JOIN bots b ON b.id = a.bot_id WHERE b.name = '${name}'`) === '1', 'o bot não recebeu o acesso')
    await dot.shot('continuou')
  },

  async agent(dot) {
    const name = unique('Nav')
    await dot.login()
    await dot.hatch(name)
    await dot.button('Adicionar fotos, arquivos e plugins').click()
    await dot.page.getByRole('menuitemcheckbox', { name: 'WhatsApp' }).click()
    await dot.page.keyboard.press('Escape')
    await dot.send('Veja as conversas novas')
    const card = dot.page.locator('.browse-card')
    await card.waitFor()
    await dot.shot('card')
    await dot.page.locator('.browse-card:not(.status-queued):not(.status-running)').waitFor({ timeout: 40_000 })
    await dot.shot('fim')
    const status = (await card.getAttribute('class')).match(/status-(\w+)/)[1]
    const state = dot.sql(`SELECT state FROM agent_jobs WHERE bot_name = '${name}' ORDER BY id DESC LIMIT 1`)
    console.log(`  agent: card=${status} job=${state}`)
    dot.check(state === 'finished', `o job ficou em ${state}`)
    dot.check(status !== 'error', 'a navegação terminou em erro (sem internet ou sem --browser?)')
  },
}

async function main() {
  const args = process.argv.slice(2)
  const chosen = args[0] === 'run'
    ? { [basename(args[1] ?? '', '.cjs')]: require(resolve(args[1] ?? '')) }
    : Object.fromEntries((args[0] === 'all' ? Object.keys(journeys) : args).map(name => [name, journeys[name]]))
  const names = Object.keys(chosen)
  if (!names.length || names.some(name => !chosen[name])) {
    console.error(`Uso: drive.cjs all | run arquivo.cjs | ${Object.keys(journeys).join(' | ')}`)
    process.exit(2)
  }
  const browser = await chromium.launch()
  let failed = false
  await Promise.all(names.map(async name => {
    const context = await browser.newContext({ viewport: { width: 1280, height: 850 }, locale: 'pt-BR' })
    const dot = await session(context, name)
    try {
      await chosen[name](dot)
      check(!dot.faults.length, dot.faults.join('; '))
      console.log(`ok     ${name}  → .verify/${name}/`)
    } catch (error) {
      failed = true
      await dot.shot('falha').catch(() => {})
      console.log(`FALHOU ${name}: ${error.message.split('\n')[0]}  → .verify/${name}/`)
    }
  }))
  await browser.close()
  process.exit(failed ? 1 : 0)
}

main()
