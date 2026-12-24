// Teclado do celular: a altura menor nunca pode ficar presa depois que ele fecha. Roda no CI com `npm test`.
import assert from 'node:assert/strict'
import { afterEach, beforeEach, test } from 'node:test'
import { setTimeout as sleep } from 'node:timers/promises'

import { followKeyboard } from '../src/viewport.ts'

const FULL = 896
const TYPING = 578

class Field extends EventTarget {
  field = true
  matches() { return this.field }
  blur() { focus(null) }
}

let style: Map<string, string>
let classes: Set<string>
let viewport: EventTarget & { height: number; offsetTop: number; scale: number }
let page: EventTarget & { activeElement: Field | null; hidden: boolean }
let stop: () => void

function focus(field: Field | null) {
  page.activeElement = field
  page.dispatchEvent(new Event(field ? 'focusin' : 'focusout'))
}
const height = () => style.get('--workspace-height')
const settled = () => sleep(90)

function openKeyboard() {
  focus(new Field())
  viewport.height = TYPING
  viewport.dispatchEvent(new Event('resize'))
}

beforeEach(() => {
  style = new Map()
  classes = new Set()
  viewport = Object.assign(new EventTarget(), { height: FULL, offsetTop: 0, scale: 1 })
  const root = {
    style: { setProperty: (name: string, value: string) => style.set(name, value), removeProperty: (name: string) => style.delete(name) },
    classList: {
      contains: (name: string) => classes.has(name), remove: (name: string) => classes.delete(name),
      toggle: (name: string, on: boolean) => on ? classes.add(name) : classes.delete(name),
    },
  }
  page = Object.assign(new EventTarget(), { activeElement: null, hidden: false, documentElement: root })
  const view = Object.assign(new EventTarget(), {
    visualViewport: viewport, innerHeight: FULL, scrollY: 0, scrollTo() {}, setTimeout, clearTimeout,
  })
  Object.assign(globalThis, { window: view, document: page, HTMLElement: Field, matchMedia: () => ({ matches: true }) })
  stop = followKeyboard()
})
afterEach(() => stop())

test('com o teclado aberto, o app cabe na área visível', () => {
  openKeyboard()
  assert.equal(height(), `${TYPING}px`)
  assert.ok(classes.has('keyboard-open'))
})

test('o teclado fecha sem o iPhone avisar: a tela volta inteira', async () => {
  openKeyboard()
  focus(null)
  await settled()
  assert.equal(height(), undefined)
  assert.ok(!classes.has('keyboard-open'))
})

test('um aviso atrasado com a altura antiga não encolhe a tela de novo', async () => {
  openKeyboard()
  focus(null)
  await settled()
  viewport.dispatchEvent(new Event('resize'))
  assert.equal(height(), undefined)
})

test('sair do app com o teclado aberto e voltar mostra a tela inteira', async () => {
  openKeyboard()
  page.hidden = true
  page.dispatchEvent(new Event('visibilitychange'))
  page.hidden = false
  page.dispatchEvent(new Event('visibilitychange'))
  await settled()
  assert.equal(height(), undefined)
})

test('trocar de um campo para outro mantém a altura do teclado', async () => {
  openKeyboard()
  focus(null)
  focus(new Field())
  await settled()
  assert.equal(height(), `${TYPING}px`)
})
