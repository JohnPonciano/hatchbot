import test from 'node:test'
import assert from 'node:assert/strict'
import { readCsv } from '../src/csv.ts'
import { labelOf, mainList, period, readData, rowOf } from '../src/readable.ts'

test('lê JSON inteiro, em bloco de código e cortado no meio', () => {
  assert.deepEqual(readData('```json\n{"a":1}\n```'), { a: 1 })
  assert.deepEqual(readData('{"tasks": [{"id": "a", "title": "Pagar, já"}, {"id": "b", "ti', true),
    { tasks: [{ id: 'a', title: 'Pagar, já' }, { id: 'b' }] })
  assert.equal(readData('[Fonte] veja o anexo', true), undefined)
  assert.equal(readData('{"a": 1', false), undefined)
  assert.equal(readData('Tudo certo'), undefined)
})

test('compromisso e e-mail viram linhas com título, data e link seguro', () => {
  const event = rowOf({ title: 'Reunião', start: '2020-01-02T09:00:00', end: '2020-01-02T10:00:00', url: 'https://x.co/a', id: '9' })
  assert.equal(event.title, 'Reunião')
  assert.match(event.when, /2 de jan de 2020, 09:00–10:00/)
  assert.deepEqual(event.details, [])
  assert.equal(rowOf({ name: 'A', url: 'javascript:alert(1)' }).url, undefined)
  assert.equal(rowOf({ id: 1 }), undefined)
  assert.match(period('2020-01-02', '2020-01-03'), /^2 de jan de 2020$/)
})

test('acha a lista principal sem esconder o resto do conteúdo', () => {
  assert.equal(mainList({ results: [{ a: 1 }], has_more: false }).length, 1)
  assert.equal(mainList({ results: [{ a: 1 }], author: { name: 'Ana' } }), undefined)
  assert.equal(mainList({ taskLists: [], hasMoreItems: false, next_cursor: null, total: 0 }).length, 0)
  // E-mail curto sem anexo: a lista vazia não pode esconder a mensagem.
  assert.equal(mainList({ id: '1', subject: 'Oi', from: 'a@b.c', attachments: [], body: 'Tudo bem?' }), undefined)
  assert.equal(mainList(['a', 'b']), undefined)
})

test('dá nome legível às ferramentas', () => {
  assert.equal(labelOf('agenda_consultar', 'Google pessoal'), 'Consultar a agenda')
  assert.equal(labelOf('notion-create-pages', 'Notion'), 'Create pages')
})

test('lê CSV com aspas e separador brasileiro', () => {
  assert.deepEqual(readCsv('\uFEFFnome;valor\r\n"Silva; ""Zé""";1,5\r\n'), [['nome', 'valor'], ['Silva; "Zé"', '1,5']])
  assert.deepEqual(readCsv('a,b\n1,\n'), [['a', 'b'], ['1', '']])
})
