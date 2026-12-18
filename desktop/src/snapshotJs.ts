// Scripts de página portados de browser/service.py (mesma semântica = mesmo
// comportamento do bot, seja na nuvem ou no computador da pessoa).

export const SNAPSHOT_JS = String.raw`() => {
  const clearZz = (root) => {
    for (const old of root.querySelectorAll('[data-zz]')) old.removeAttribute('data-zz')
    for (const el of root.querySelectorAll('*')) if (el.shadowRoot) clearZz(el.shadowRoot)
  }
  clearZz(document)
  const selector = 'a[href],button,input:not([type=hidden]),textarea,select,summary,' +
    '[role=button],[role=link],[role=textbox],[role=tab],[role=menuitem],[role=option],' +
    '[role=checkbox],[role=combobox],[role=searchbox],[contenteditable=""],[contenteditable=true],' +
    '[role=listitem],[role=row],[role=gridcell],[role=treeitem],[role=article]'
  const elements = []
  let index = 0
  let sawShadow = false
  const shadowText = []
  const nodes = []
  const collect = (root) => {
    for (const el of root.querySelectorAll('*')) {
      if (el.shadowRoot) {
        sawShadow = true
        shadowText.push(el.shadowRoot.textContent || '')
        collect(el.shadowRoot)
      }
      if (el.matches(selector)) nodes.push(el)
    }
  }
  collect(document)
  for (const el of nodes) {
    if (elements.length >= 60) break
    const box = el.getBoundingClientRect()
    if (box.width < 2 || box.height < 2 || box.bottom < 0 || box.top > innerHeight * 2) continue
    const style = getComputedStyle(el)
    if (style.visibility === 'hidden' || style.display === 'none' || el.disabled) continue
    const type = (el.getAttribute('type') || '').toLowerCase()
    const secret = type === 'password'
    const raw = el.getAttribute('aria-label') || (secret ? '' : el.innerText || el.value) ||
      el.getAttribute('placeholder') || el.getAttribute('title') || el.getAttribute('alt') ||
      el.getAttribute('name') || (secret ? 'senha' : '')
    index += 1
    el.setAttribute('data-zz', String(index))
    elements.push({
      index, tag: el.tagName.toLowerCase(), kind: type || el.getAttribute('role') || null,
      label: String(raw).replace(/\s+/g, ' ').trim().slice(0, 80),
      visible: box.top >= 0 && box.bottom <= innerHeight,
      cx: Math.round((box.left + box.width / 2) / Math.max(1, innerWidth) * 1000) / 1000,
      cy: Math.round((box.top + box.height / 2) / Math.max(1, innerHeight) * 1000) / 1000,
    })
  }
  let text = (document.body ? document.body.innerText : '')
  if (shadowText.length) text += '\n' + shadowText.join('\n')
  text = text.replace(/\n{3,}/g, '\n\n')
  const textLimit = 12000
  const textTruncated = text.length > textLimit
  const root = document.scrollingElement || document.documentElement
  let scrollTarget = document.elementFromPoint(innerWidth / 2, innerHeight / 2)
  while (scrollTarget && scrollTarget !== root) {
    if (/^(auto|scroll)$/.test(getComputedStyle(scrollTarget).overflowY) &&
        scrollTarget.scrollHeight > scrollTarget.clientHeight) break
    scrollTarget = scrollTarget.parentElement
  }
  scrollTarget ||= root
  let viewportText = ''
  if (textTruncated && document.body) {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
    const range = document.createRange()
    for (let i = 0; i < 5000 && walker.nextNode() && viewportText.length < 3500; i++) {
      const node = walker.currentNode
      if (!node.data.trim() || !node.parentElement ||
          /^(SCRIPT|STYLE|NOSCRIPT)$/.test(node.parentElement.tagName) ||
          getComputedStyle(node.parentElement).visibility !== 'visible') continue
      range.selectNodeContents(node)
      const box = range.getBoundingClientRect()
      if (box.width && box.height && box.bottom > 0 && box.top < innerHeight &&
          box.right > 0 && box.left < innerWidth) viewportText += node.data.trim().slice(0, 3500) + '\n'
    }
  }
  let canvasArea = 0
  for (const c of document.querySelectorAll('canvas')) {
    const b = c.getBoundingClientRect()
    canvasArea += b.width * b.height
  }
  const list = document.querySelector('[role=list],[role=grid],[role=tree]')
  const virtualized = !!list && list.scrollHeight > list.clientHeight * 1.5
  const spa = !!document.querySelector('#root,#app,[data-reactroot],#__next,[ng-version]')
  const render = canvasArea > innerWidth * innerHeight * 0.5 ? 'canvas'
    : sawShadow ? 'shadow' : virtualized ? 'virtualized'
    : document.querySelector('iframe') ? 'iframe' : spa ? 'spa' : 'static'
  return {
    url: location.href, title: document.title, text: text.slice(0, textLimit), elements, render,
    viewport_text: viewportText.slice(0, 3500), text_truncated: textTruncated,
    scroll_y: Math.max(0, Math.round(scrollTarget.scrollTop)),
    scroll_max_y: Math.max(0, scrollTarget.scrollHeight - scrollTarget.clientHeight),
  }
}`

export const HEAL_JS = String.raw`async (target) => {
  const selector = 'a[href],button,input:not([type=hidden]),textarea,select,summary,' +
    '[role=button],[role=link],[role=textbox],[role=tab],[role=menuitem],[role=option],' +
    '[role=checkbox],[role=combobox],[role=searchbox],[contenteditable=""],[contenteditable=true],' +
    '[role=listitem],[role=row],[role=gridcell],[role=treeitem],[role=article]'
  const norm = (value) => String(value || '').replace(/\s+/g, ' ').trim().toLowerCase()
  const wanted = norm(target.label)
  const head = wanted.slice(0, 30)
  let best = null
  let bestScore = 0
  const consider = (el) => {
    const box = el.getBoundingClientRect()
    if (box.width < 2 || box.height < 2) return
    const style = getComputedStyle(el)
    if (style.visibility === 'hidden' || style.display === 'none' || el.disabled) return
    const type = (el.getAttribute('type') || '').toLowerCase()
    const secret = type === 'password'
    const raw = el.getAttribute('aria-label') || (secret ? '' : el.innerText || el.value) ||
      el.getAttribute('placeholder') || el.getAttribute('title') || el.getAttribute('alt') ||
      el.getAttribute('name') || ''
    const label = norm(raw)
    let score = 0
    if (wanted && label === wanted) score = 4
    else if (wanted && head && label.startsWith(head)) score = 3
    else if (wanted && head && label.includes(head)) score = 2
    else if (wanted && wanted.includes(label) && label.length >= 8) score = 1
    if (score === 0) return
    if (target.tag && el.tagName.toLowerCase() === target.tag) score += 0.5
    const kind = type || el.getAttribute('role') || ''
    if (target.kind && kind === target.kind) score += 0.5
    const visible = box.top >= 0 && box.bottom <= innerHeight ? 0.5 : 0
    if (score + visible > bestScore) { bestScore = score + visible; best = el }
  }
  const collect = (root) => {
    for (const el of root.querySelectorAll('*')) {
      if (el.shadowRoot) collect(el.shadowRoot)
      if (el.matches(selector)) consider(el)
    }
  }
  collect(document)
  if (!best) return false
  for (const old of document.querySelectorAll('[data-zz="' + target.index + '"]')) {
    if (old !== best) old.removeAttribute('data-zz')
  }
  best.setAttribute('data-zz', String(target.index))
  return true
}`

export const CURSOR_JS = String.raw`() => {
  if (document.getElementById('zaizai-cursor-host')) return
  const host = document.createElement('div')
  host.id = 'zaizai-cursor-host'
  host.style.cssText = 'position:fixed;left:0;top:0;width:0;height:0;z-index:2147483647;pointer-events:none;'
  const shadow = host.attachShadow({mode: 'closed'})
  shadow.innerHTML = '<div id="c" style="position:fixed;left:0;top:0;width:20px;height:20px;transform:translate(-2px,-2px);transition:transform .18s ease-out;will-change:transform">' +
    '<svg width="20" height="20" viewBox="0 0 20 20"><path d="M3 1 L17 10 L10 12 L13 19 L10.5 20 L7.5 13 L3 17 Z" fill="white" stroke="black" stroke-width="1.2"/></svg></div>'
  document.documentElement.appendChild(host)
  const cursor = shadow.getElementById('c')
  const move = (x, y) => { cursor.style.transform = 'translate(' + (x - 2) + 'px,' + (y - 2) + 'px)' }
  window.addEventListener('mousemove', event => move(event.clientX, event.clientY), {passive: true})
  window.addEventListener('mousedown', () => { cursor.style.opacity = '.55' })
  window.addEventListener('mouseup', () => { cursor.style.opacity = '1' })
  move(window.innerWidth / 2, window.innerHeight / 2)
}`

export const WHATSAPP_PROBE = String.raw`() => {
  if (document.querySelector('#pane-side')) return 'ready'
  if (document.querySelector('[data-ref] canvas, canvas[aria-label], [data-testid="qrcode"]'))
    return 'login'
  return null
}`

export const WHATSAPP_CHATS = String.raw`() => {
  const rows = document.querySelectorAll('#pane-side [role="listitem"], #pane-side [role="row"]')
  const found = []
  for (const row of rows) {
    if (found.length >= 10) break
    let unread = 0
    for (const badge of row.querySelectorAll('span[aria-label]')) {
      const label = badge.getAttribute('aria-label') || ''
      const match = label.match(/(\d+)\s+(mensage|unread)/i) ||
        (/(não lida|unread)/i.test(label) && (badge.innerText || '').match(/(\d+)/))
      if (match) { unread = Number(match[1]); break }
    }
    if (!unread) continue
    const titles = [...row.querySelectorAll('span[title]')].map(span => span.getAttribute('title'))
    const name = (titles[0] || (row.innerText || '').split('\n')[0] || '').trim()
    const preview = (titles.length > 1 ? titles[titles.length - 1] : '') || ''
    found.push({ name: name.slice(0, 80), unread, preview: preview.replace(/\s+/g, ' ').slice(0, 200) })
  }
  return found
}`

export const SITE_TEXT_JS = String.raw`() => document.body ? document.body.innerText : ''`
