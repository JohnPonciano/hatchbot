// Login num site pelo celular: o cartão chega sozinho no chat, pede o código no mesmo lugar e o cofre guarda.
// Precisa de `dot.py up --browser`. O site é servido aqui, dentro do Chromium do bot.
const { crc32 } = require('node:zlib')
const { join } = require('node:path')
const { chromium, devices } = require('playwright')

const SITE = 'loja.example'
const PAGE = right => `<!doctype html><meta charset="utf-8"><title>Loja</title><style>body{font:20px sans-serif;display:grid;place-items:center;height:90vh}
  form{display:grid;gap:14px;width:380px}input,button{font:inherit;padding:14px}</style>
  <form><h1>Entrar na Loja</h1><input name="username" aria-label="Usuário ou e-mail"><input type="password" name="password"><p></p><button>Entrar</button></form>
  <script>document.querySelector('form').addEventListener('submit', e => { e.preventDefault()
    if (e.target.password.value !== '${right}') { document.querySelector('p').textContent = 'Senha incorreta'; return }
    document.body.innerHTML = '<form><h1>Digite o código do SMS</h1><input inputmode="numeric" aria-label="Código"></form>'
    document.querySelector('form').addEventListener('submit', s => { s.preventDefault(); document.body.textContent = 'Bem-vindo' }) })</script>`

module.exports = async dot => {
  const unique = Date.now().toString(36).slice(-5)
  const [name, secret] = [`Lia${unique}`, `Senha-${unique}`]
  await dot.login()
  const bot = await dot.page.evaluate(async body => (await (await fetch('/api/bots', {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Dot-Request': '1' }, body: JSON.stringify(body),
  })).json()).id, { name, focus: 'messages', instructions: 'Ajude a equipe.' })

  const context = await dot.page.context().browser().newContext({
    ...devices['iPhone 13'], locale: 'pt-BR', storageState: await dot.page.context().storageState(),
  })
  const phone = await context.newPage()
  phone.setDefaultTimeout(20_000)
  let shots = 0
  const shot = label => phone.screenshot({ path: join(dot.folder, `celular-${++shots}-${label}.png`) })
  await phone.goto(`${dot.base}/?bot=${bot}`)
  await phone.getByRole('button', { name: /navegador/i }).first().click()
  const panel = phone.getByRole('dialog', { name: `Navegador de ${name}` })
  await panel.getByRole('img', { name: `Tela do navegador de ${name}` }).waitFor()

  // A mesma porta de depuração que o navegador do bot já abre para o motor opcional.
  const inside = await chromium.connectOverCDP(`http://127.0.0.1:${9222 + crc32(bot) % 1000}`)
  await inside.contexts()[0].route(`https://${SITE}/**`, route => route.fulfill({ body: PAGE(secret), contentType: 'text/html; charset=utf-8' }))
  await panel.getByLabel('Endereço').fill(`https://${SITE}/conta`)
  await panel.getByLabel('Endereço').press('Enter')

  // O navegador sai da frente e o cartão aparece na conversa.
  const chat = phone.getByRole('region', { name: `Conversa com ${name}` })
  const card = chat.locator('.site-login-card').last()
  await card.waitFor()
  dot.check(await panel.count() === 0, 'o navegador continuou na frente do chat')
  await phone.waitForTimeout(700)
  await shot('cartao')
  const bar0 = await phone.locator('.site-login-head').last().boundingBox()
  dot.check(bar0.y > 55, 'o topo do cartão ficou escondido')
  const fill = async password => {
    await card.getByLabel('E-mail ou usuário').fill('ana')
    await card.getByLabel('Senha').fill(password)
    await card.getByRole('button', { name: 'Entrar', exact: true }).click()
  }
  await fill('errada')
  await card.getByRole('alert').waitFor()
  await shot('senha-recusada')
  dot.check(dot.sql(`SELECT count(*) FROM site_logins WHERE bot_id = '${bot}'`) === '0', 'a senha errada foi para o cofre')
  await fill(secret)
  await card.getByLabel('Código').waitFor()
  await phone.waitForTimeout(400)
  await shot('codigo')
  const wide = await card.boundingBox()
  dot.check(wide.x + wide.width <= 380, 'o cartão passou da largura da tela')
  dot.check(dot.sql(`SELECT count(*) FROM site_logins WHERE bot_id = '${bot}' AND encrypted_password NOT LIKE '%${secret}%'`) === '1', 'o login não foi guardado')
  await card.getByLabel('Código').fill('123456')
  await card.getByRole('button', { name: 'Confirmar código' }).click()
  await card.getByText('Login feito').waitFor()
  await phone.waitForTimeout(400)
  await shot('login-feito')
  dot.check(!(await chat.innerText()).includes(secret), 'a senha apareceu na conversa')

  // Abriu o site de novo: agora entra com um toque.
  await phone.getByRole('button', { name: /navegador/i }).first().click()
  await panel.getByRole('button', { name: 'Recarregar' }).waitFor()
  await panel.getByLabel('Endereço').fill(`https://${SITE}/conta`)
  await panel.getByLabel('Endereço').press('Enter')
  await card.getByRole('button', { name: 'Entrar como ana' }).waitFor()
  await phone.waitForTimeout(700)
  await shot('um-toque')

  // Quem prefere o site abre por ali, e tocar num campo traz a barra que chama o teclado.
  await card.getByRole('button', { name: 'Usar outro login' }).click()
  await card.getByRole('button', { name: 'Abrir o site' }).click()
  const image = panel.getByRole('img', { name: `Tela do navegador de ${name}` })
  await image.waitFor()
  const page = inside.contexts()[0].pages().find(item => item.url().includes(SITE))
  const field = await page.locator('input[name=username]').boundingBox()
  const { width, height } = await page.evaluate(() => ({ width: innerWidth, height: innerHeight }))
  await phone.waitForTimeout(1500)
  const frame = await image.boundingBox()
  await phone.touchscreen.tap(frame.x + (field.x + field.width / 2) / width * frame.width, frame.y + (field.y + field.height / 2) / height * frame.height)
  const bar = panel.getByRole('textbox', { name: 'Escrever em Usuário ou e-mail' })
  await bar.waitFor()
  await bar.fill('ana')
  await panel.getByRole('button', { name: 'Escrever' }).click()
  await page.waitForFunction(() => document.querySelector('input[name=username]').value === 'ana')
  await shot('barra-de-teclado')
  await context.close()

  await dot.menu('Perfil')
  const vault = dot.page.locator('.vault-panel')
  await vault.getByText(`ana · ${name}`).scrollIntoViewIfNeeded()
  await dot.shot('cofre')
  dot.check(!(await dot.page.locator('body').innerText()).includes(secret), 'a senha apareceu na tela')
  dot.page.once('dialog', dialog => dialog.accept())
  await vault.locator('li', { hasText: name }).getByRole('button').click()
  await vault.getByText(`ana · ${name}`).waitFor({ state: 'detached' })
}
