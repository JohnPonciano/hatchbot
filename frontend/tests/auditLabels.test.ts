// Todo registro de auditoria do servidor tem nome em português na tela. Roda no CI com `npm test`.
import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { test } from 'node:test'

import { eventLabel, hasLabel } from '../src/auditLabels.ts'

const app = new URL('../../backend/app/', import.meta.url)

/** Texto de cada chamada `audit(...)`, com os parênteses fechados. */
function calls(source: string) {
  return [...source.matchAll(/(?<!def )\baudit\(/g)].map(({ index }) => {
    let depth = 0
    for (let end = index + 5; end < source.length; end++) {
      if (source[end] === '(') depth++
      else if (source[end] === ')' && --depth === 0) return source.slice(index, end)
    }
    return ''
  })
}

test('cada registro de auditoria tem um nome em português', () => {
  const found = new Set<string>()
  for (const file of readdirSync(app).filter(name => name.endsWith('.py'))) {
    for (const call of calls(readFileSync(new URL(file, app), 'utf8'))) {
      for (const [, name] of call.matchAll(/(?<![f\w[(])"((?:[a-z]+\.[a-z_]+)|(?:workspace|invite|member|external_ai)_[a-z_]+)"/g)) found.add(name)
    }
  }
  assert.ok(found.size > 40, `só ${found.size} registros encontrados: o teste parou de ler o servidor`)
  assert.deepEqual([...found].filter(name => !hasLabel(name)), [])
})

test('registro desconhecido não mostra o nome interno', () => {
  assert.equal(eventLabel('algo.novo_interno'), 'Mudança registrada')
})
