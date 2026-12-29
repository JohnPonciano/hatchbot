// Memória que se corrige: a troca pedida pelo bot só vale depois do OK, e o antigo sai junto.
module.exports = async dot => {
  const page = dot.page
  await dot.login()
  const tag = Date.now().toString(36)
  const old = `O corte ${tag} custa R$ 50`
  const fresh = `O corte ${tag} custa R$ 60`
  const saved = text => dot.sql(`SELECT count(*) FROM bot_memories WHERE status = 'confirmed' AND content = '${text}'`).trim()
  await dot.send(`lembra que ${old}`)
  await page.getByText(`Guardei na memória: ${old}`).first().waitFor()

  // O item mais novo é o número 1.
  const swap = async () => {
    const cards = page.locator('.memory-card')
    const before = await cards.count()
    await dot.send(`troca o item 1 da memória por ${fresh}`)
    const card = cards.nth(before)
    await card.getByText('Corrigir a memória').waitFor()
    await card.getByText(old).waitFor()
    dot.check(saved(old) === '1' && saved(fresh) === '0', 'a memória mudou antes do OK')
    return card
  }
  const refused = await swap()
  await dot.shot('memoria-antes-e-agora')
  await refused.getByRole('button', { name: 'Deixar como estava' }).click()
  await refused.getByText('Não guardado').waitFor()
  dot.check(saved(old) === '1' && saved(fresh) === '0', 'recusar a troca mexeu na memória')

  const accepted = await swap()
  await accepted.getByRole('button', { name: 'Trocar' }).click()
  await accepted.getByText('Guardado na memória').waitFor()
  dot.check(saved(old) === '0' && saved(fresh) === '1', 'o antigo e o novo ficaram juntos')
  await dot.shot('memoria-trocada')
}
