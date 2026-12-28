// Chegada de quem ainda não tem bots.
const button = (page, name) => page.getByRole('button', { name, exact: true })

/** O mínimo da ficha: o que vende, ramo, preços e horário. O resto fica para depois. */
async function fillMinimum(page) {
  await page.getByText('Produtos', { exact: true }).click()
  await page.getByRole('textbox', { name: 'Ramo' }).fill('Loja')
  await page.getByRole('textbox', { name: 'Produtos, com preço' }).fill('Caneca R$ 40')
  await page.getByRole('textbox', { name: 'Horário de atendimento' }).fill('Seg a sex, 9h às 18h')
}

/** Passa pelo primeiro acesso, ou fecha as novidades. Quem administra só pula depois de confirmar a empresa. */
exports.arrive = async page => {
  const [skip, news, start] = ['Pular por agora', 'Entendi', 'Começar'].map(name => button(page, name))
  await skip.or(news).or(start).first().waitFor()
  if (!await skip.or(news).first().isVisible()) {
    await start.click()
    const byHand = button(page, 'Preencher à mão')
    const right = button(page, 'Está certo')
    await byHand.or(right).waitFor()
    if (await byHand.isVisible()) {
      await byHand.click()
      await fillMinimum(page)
    }
    await right.click()
  }
  await skip.or(news).first().click()
}

/** Sem o nome da empresa não há saída: nem pular, nem bot avulso, nem seguir. */
exports.needsName = async dot => {
  const name = dot.page.getByRole('textbox', { name: 'Nome da empresa' })
  await name.waitFor()
  const registered = await name.inputValue()
  dot.check(registered !== '', 'o nome do cadastro não veio preenchido')
  await name.fill(' ')
  dot.check(await button(dot.page, 'Preencher ficha').isDisabled(), 'seguiu sem o nome da empresa')
  dot.check(await button(dot.page, 'Preencher à mão').isDisabled(), 'preencheu à mão sem o nome da empresa')
  for (const exit of ['Pular por agora', 'Criar um bot do zero']) dot.check(await button(dot.page, exit).count() === 0, `dá para sair sem o nome: ${exit}`)
  await dot.page.waitForTimeout(400)
  await dot.shot('sem-nome')
  await name.fill(registered)
}

/** Etapa da empresa ao criar uma equipe: sem a ficha não passa. */
exports.companyStep = async dot => {
  await dot.page.getByRole('heading', { name: 'Conte sobre a empresa.' }).waitFor()
  await button(dot.page, 'Salvar e continuar').click()
  dot.check(await dot.page.getByRole('radio', { name: 'Serviços' }).evaluate(input => !input.checkValidity()), 'passou sem dizer o que a empresa vende')
  await dot.page.getByText('Serviços', { exact: true }).click()
  await dot.page.getByText('Mais detalhes').click()
  await dot.page.getByRole('textbox', { name: /Outras regras da agenda/ }).waitFor()
  await dot.page.waitForTimeout(400)
  await dot.shot('empresa')
  await dot.page.getByText('Produtos', { exact: true }).click()
  await dot.page.getByRole('textbox', { name: 'Ramo' }).fill('Loja de roupas')
  await dot.page.getByRole('textbox', { name: /Produtos, com preço/ }).fill('Vestido midi R$ 189')
  await dot.page.getByRole('textbox', { name: 'Horário de atendimento' }).fill('Seg a sáb, 9h às 18h')
  await button(dot.page, 'Salvar e continuar').click()
}

/** Com a ficha pronta, a equipe nova só escolhe: a que existe ou outra. Todas aparecem em Empresa. */
exports.secondCard = async (dot, main) => {
  await button(dot.page, 'Abrir bots e atalhos').click()
  await dot.button('Chocar novo bot').click()
  await dot.button(/^Uma equipe/).click()
  await dot.page.getByRole('textbox', { name: 'Nome do espaço' }).fill('Clínica')
  await button(dot.page, 'Continuar').click()
  const options = dot.page.getByRole('group', { name: 'Ficha da equipe' })
  await options.locator('[aria-pressed=true]', { hasText: 'Nova ficha da empresa' }).waitFor()
  dot.check(await options.locator('[aria-pressed=false]', { hasText: main }).count() === 1, 'a ficha que já existe não pode vir escolhida')
  dot.check(await dot.page.getByRole('textbox').count() === 0, 'pediu para preencher de novo uma ficha pronta')
  await dot.page.waitForTimeout(400)
  await dot.shot('fichas')
  await button(dot.page, 'Continuar').click()
  await dot.page.getByRole('textbox', { name: 'Nome da empresa' }).fill('Clínica Sol')
  await dot.page.getByText('Serviços', { exact: true }).click()
  await dot.page.getByRole('textbox', { name: 'Ramo' }).fill('Clínica de estética')
  await dot.page.getByRole('textbox', { name: /^Serviços, com preço/ }).fill('Limpeza de pele R$ 180')
  await dot.page.getByRole('textbox', { name: 'Horário de atendimento' }).fill('Seg a sex, 9h às 18h')
  await button(dot.page, 'Salvar e continuar').click()
  await dot.page.getByRole('textbox', { name: 'Trabalho da equipe' }).fill('Atender clientes no WhatsApp')
  await button(dot.page, 'Montar equipe').click()
  await button(dot.page, 'Criar 1 bot').click()
  await dot.page.getByRole('region', { name: 'Conversa com Lia' }).waitFor()
  const lia = dot.sql(`SELECT count(*) FROM bots b JOIN team_spaces t ON t.owner_id = b.user_id JOIN company_cards k ON k.id = t.card_id
    JOIN companies c ON c.id = t.company_id WHERE c.name = '${main}' AND k.profile->>'name' = 'Clínica Sol' AND b.instructions NOT LIKE '%da loja%'`)
  dot.check(lia === '1', 'a Lia da clínica nasceu com outra ficha ou com texto de loja')
  // Ficha de antes dos campos de agenda: a tela Empresa abre do mesmo jeito.
  dot.sql(`UPDATE company_cards SET profile = profile - 'visit_length' - 'cancel_rule' - 'visit_place' WHERE profile->>'name' = 'Clínica Sol'`)
  await button(dot.page, 'Abrir bots e atalhos').click()
  await dot.menu('Empresa')
  await dot.button(`Editar ficha ${main}`).waitFor()
  await dot.page.waitForTimeout(400)
  await dot.shot('todas-as-fichas')
  await dot.button('Editar ficha Clínica Sol').click()
  await dot.page.getByRole('textbox', { name: 'Horário de atendimento' }).fill('Seg a sex, 9h às 18h')
  await button(dot.page, 'Salvar ficha').click()
  await dot.page.getByText('Salvo. Os bots já usam na próxima mensagem.').waitFor()
}

/** A ficha volta como resumo para confirmar. A duração e o jeito do atendimento são campos próprios. */
exports.confirmCard = async dot => {
  await dot.page.getByRole('heading', { name: 'Entendi certo?' }).waitFor()
  dot.check(await dot.page.getByText('R$ 180').first().isVisible(), 'a ficha não trouxe os preços')
  await dot.page.waitForTimeout(400)
  await dot.shot('entendi')
  await button(dot.page, 'Corrigir ou completar').click()
  dot.check(await dot.page.getByRole('radio', { name: 'Serviços' }).isChecked(), 'a clínica deveria sair como serviço')
  dot.check(await dot.page.getByPlaceholder(/Vestido|ar-condicionado/).count() === 0, 'exemplo de outro ramo na ficha da clínica')
  dot.check(await dot.page.getByRole('combobox', { name: 'Quanto dura cada atendimento' }).isVisible() === false, 'a ficha já abriu com todos os campos')
  await dot.page.getByRole('textbox', { name: 'Ramo' }).fill('Clínica de estética')
  await dot.page.getByText('Mais detalhes').click()
  await dot.page.getByRole('combobox', { name: 'Quanto dura cada atendimento' }).fill('50 minutos')
  await dot.page.getByRole('combobox', { name: /cancelar ou remarcar/ }).fill('Até 24 horas antes')
  await dot.page.getByText('Presencial', { exact: true }).click()
  await dot.page.getByRole('group', { name: 'Como é o atendimento?' }).scrollIntoViewIfNeeded()
  await dot.page.waitForTimeout(400)
  await dot.shot('ficha')
}

/** A primeira resposta chega pronta, com um cliente de teste que pergunta pelo que a empresa vende. */
exports.testCustomer = async dot => {
  const draft = dot.page.getByRole('textbox', { name: /Resposta de Lia/ })
  await draft.waitFor()
  dot.check((await dot.page.getByRole('textbox', { name: 'Mensagem do cliente' }).inputValue()).includes('limpeza de pele'), 'o cliente de teste não falou do serviço da empresa')
  dot.check((await draft.inputValue()).includes('R$ 180'), 'a primeira resposta não usou a ficha')
  await dot.page.waitForTimeout(400)
  await dot.shot('cliente-de-teste')
}

/** Loja vê as plataformas de venda no topo, e a agenda não é sugerida. */
exports.shopCards = async dot => {
  await dot.menu('Integrações')
  const shop = dot.page.locator('.tool-group', { hasText: 'Sua loja online' })
  await shop.getByRole('button', { name: 'Conectar Mercado Livre' }).waitFor()
  const fit = dot.page.locator('.tool-group', { hasText: 'Sugeridas para a sua empresa' })
  await fit.getByText('Mercado Pago', { exact: true }).waitFor()
  dot.check(await fit.getByText('Google Agenda').count() === 0, 'sugeriu agenda para uma loja')
  await dot.page.waitForTimeout(400)
  await dot.shot('ferramentas-da-loja')
  await shop.getByRole('button', { name: 'Conectar Nuvemshop' }).click()
  await dot.page.getByRole('dialog', { name: 'Qual bot vai usar: Nuvemshop?' }).getByRole('button', { name: 'Lia' }).waitFor()
  await dot.page.keyboard.press('Escape')
}
