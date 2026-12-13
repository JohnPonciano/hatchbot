import test from 'node:test'
import assert from 'node:assert/strict'
import { tableCsv } from '../src/csv.ts'

test('preserva acentos, aspas, delimitadores e quebras internas', () => {
  assert.equal(tableCsv([['ação;', '"'], ['a\nb', '']]), '\uFEFF"ação;";""""\r\n"a\nb";""')
})

test('neutraliza fórmulas e mantém números negativos', () => {
  for (const value of ['=1+2', ' +1', '\t@x', '\u200b-2+3']) {
    assert.equal(tableCsv([[value]]), '\uFEFF"\'' + value + '"')
  }
  assert.equal(tableCsv([['-2,5']]), '\uFEFF"-2,5"')
})
