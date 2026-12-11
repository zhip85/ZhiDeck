/*! ZhiDeck website widget and H5 page — one self-contained script, no dependencies.
 *  Embed:  <script src="https://API_HOST/v1/widget.js" data-site-key="bw_site_..." async></script>
 *  H5:     the page served at /h5/{tenant}/{path} loads it with data-h5="{tenant}/{path}" (full screen or bottom drawer).
 *  Optional attributes: data-api-base (override the API address).
 *  API: window.ZhiDeckWidget.open() / .close(). The BeeWorkWidget global and
 *  data-beework-widget selector are deprecated aliases.
 */
(function () {
  'use strict'
  // Reuse the existing instance if a cached legacy script already initialized it.
  var existingWidget = window.ZhiDeckWidget || window.BeeWorkWidget
  if (existingWidget) {
    window.ZhiDeckWidget = existingWidget
    window.BeeWorkWidget = existingWidget // Deprecated alias.
    var existingHost = document.querySelector('[data-beework-widget]')
    if (existingHost) existingHost.setAttribute('data-zhideck-widget', '')
    return
  }

  var script = document.currentScript || document.querySelector('script[data-site-key], script[data-h5]')
  if (!script) return
  var siteKey = script.getAttribute('data-site-key')
  var h5Target = script.getAttribute('data-h5') // "{tenant}/{path}" on an H5 page
  if (!siteKey && !h5Target) return
  var storeId = siteKey || 'h5_' + h5Target
  var apiBase = (script.getAttribute('data-api-base') || new URL(script.src, window.location.href).origin).replace(/\/$/, '')

  function read(kind) {
    var key = 'zhideck_' + kind + '_' + storeId
    var legacyKey = 'bw_' + kind + '_' + storeId
    try {
      var value = window.localStorage.getItem(key)
      var legacy = window.localStorage.getItem(legacyKey)
      if (legacy !== null) {
        try {
          if (value === null) window.localStorage.setItem(key, legacy)
          window.localStorage.removeItem(legacyKey)
        } catch (e) { /* keep the existing value if storage is full or read-only */ }
      }
      return value !== null ? value : legacy
    } catch (e) { return null }
  }
  function write(kind, value) {
    var key = 'zhideck_' + kind + '_' + storeId
    try {
      if (value === null) window.localStorage.removeItem(key)
      else window.localStorage.setItem(key, value)
      window.localStorage.removeItem('bw_' + kind + '_' + storeId)
    } catch (e) { /* private mode */ }
  }

  var session = null // { token, visitorId, expiresAt, config }
  var conversationId = read('conversation')
  var busy = false

  // -- API ------------------------------------------------------------------------------------------------

  async function openSession() {
    var h5 = h5Target ? { tenant: h5Target.slice(0, h5Target.indexOf('/')), path: h5Target.slice(h5Target.indexOf('/')) } : null
    var response = await fetch(apiBase + (h5 ? '/v1/h5/session' : '/v1/widget/session'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(h5 ? { tenant: h5.tenant, path: h5.path, visitor_id: read('visitor') || undefined } : { site_key: siteKey, visitor_id: read('visitor') || undefined }),
    })
    var body = await response.json().catch(function () { return {} })
    if (!response.ok) throw new Error((body.error && body.error.message) || '无法连接客服')
    write('visitor', body.visitor_id)
    session = { token: body.token, visitorId: body.visitor_id, expiresAt: Date.now() + (body.expires_in - 60) * 1000, config: body.config }
    return session
  }

  async function ensureSession() {
    if (!session || Date.now() >= session.expiresAt) await openSession()
    return session
  }

  // Reads the server-sent events of a streamed reply and reports them through the callbacks.
  async function streamChat(request, handlers, retried) {
    var current = await ensureSession()
    var response = await fetch(apiBase + '/v1/widget/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + current.token },
      body: JSON.stringify(Object.assign({ conversation_id: conversationId || undefined, stream: true }, request)),
    })
    if (!response.ok) {
      var failure = await response.json().catch(function () { return {} })
      var code = failure.error && failure.error.code
      if (!retried && code === 'expired_token') { session = null; return streamChat(request, handlers, true) }
      if (code === 'conversation_not_found') { conversationId = null; write('conversation', null); return streamChat(request, handlers, true) }
      throw new Error(response.status === 429 ? '消息发送太频繁，请稍后再试' : (failure.error && failure.error.message) || '发送失败')
    }
    var reader = response.body.getReader()
    var decoder = new TextDecoder()
    var buffer = ''
    for (;;) {
      var chunk = await reader.read()
      if (chunk.done) return
      buffer += decoder.decode(chunk.value, { stream: true })
      var boundary
      while ((boundary = buffer.indexOf('\n\n')) >= 0) {
        var block = buffer.slice(0, boundary)
        buffer = buffer.slice(boundary + 2)
        var name = ''
        var data = ''
        block.split('\n').forEach(function (line) {
          if (line.indexOf('event: ') === 0) name = line.slice(7)
          else if (line.indexOf('data: ') === 0) data += line.slice(6)
        })
        if (!name || !data) continue
        var payload = JSON.parse(data)
        if (name === 'start') { conversationId = payload.conversation_id; write('conversation', conversationId) }
        else if (name === 'delta') handlers.delta(payload.text)
        else if (name === 'done') { handlers.done(payload.message.content, payload.widgets || [], payload.message_id || null, payload.citations || []); return }
        else if (name === 'error') throw new Error(payload.message || '智能体暂时无法回答')
      }
    }
  }

  // -- UI -----------------------------------------------------------------------------------------------------

  var host = document.createElement('div')
  host.setAttribute('data-zhideck-widget', '')
  host.setAttribute('data-beework-widget', '') // Deprecated selector alias.
  var root = host.attachShadow ? host.attachShadow({ mode: 'open' }) : host
  var color = '#6558d9'

  function el(tag, className, text) {
    var node = document.createElement(tag)
    if (className) node.className = className
    if (text) node.textContent = text // never innerHTML: replies are untrusted text
    return node
  }

  var style = el('style')
  style.textContent = [
    ':host{all:initial}',
    '.bw-fab{position:fixed;right:20px;bottom:20px;width:56px;height:56px;border-radius:50%;border:0;cursor:pointer;color:#fff;font-size:24px;box-shadow:0 6px 20px rgba(0,0,0,.25);z-index:2147483000}',
    '.bw-panel{position:fixed;right:20px;bottom:88px;width:360px;max-width:calc(100vw - 24px);height:520px;max-height:calc(100vh - 110px);display:none;flex-direction:column;background:#fff;border-radius:12px;box-shadow:0 12px 40px rgba(0,0,0,.28);overflow:hidden;font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#1c2321;z-index:2147483000}',
    '.bw-panel.open{display:flex}',
    '.bw-head{display:flex;justify-content:space-between;align-items:center;padding:12px 14px;color:#fff;font-weight:600}',
    '.bw-close{background:none;border:0;color:#fff;font-size:20px;cursor:pointer;line-height:1}',
    '.bw-list{flex:1;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:8px;background:#f6f7f6}',
    '.bw-msg{max-width:85%;padding:8px 11px;border-radius:10px;white-space:pre-wrap;word-break:break-word}',
    '.bw-msg.bot{align-self:flex-start;background:#fff;border:1px solid #e3e8e5}',
    '.bw-msg.user{align-self:flex-end;color:#fff}',
    '.bw-ai-tag{align-self:flex-start;margin:-4px 2px 0;font-size:11px;line-height:1.2;color:#7a847f}.bw-ai-tag.corner{margin:0 2px -4px}',
    '.bw-msg.err{align-self:center;background:#fbe4e4;color:#9b2c2c;font-size:12.5px}',
    '.bw-form{display:flex;gap:8px;padding:10px;border-top:1px solid #e3e8e5;background:#fff}',
    '.bw-input{flex:1;resize:none;border:1px solid #cfd8d3;border-radius:8px;padding:8px;font:inherit;max-height:90px}',
    '.bw-send{border:0;border-radius:8px;padding:0 14px;color:#fff;cursor:pointer;font:inherit}',
    '.bw-send[disabled]{opacity:.5;cursor:default}',
    '.bw-panel.dark{background:#1c1c22;color:#eee;border-color:#33333b}.bw-panel.dark .bw-list{background:#15151a}.bw-panel.dark .bw-msg.bot,.bw-panel.dark .bw-widget,.bw-panel.dark .bw-form{background:#24242c;border-color:#33333b;color:#eee}.bw-panel.dark .bw-input{background:#1c1c22;color:#eee;border-color:#44444d}',
    '.bw-fab.left{right:auto;left:20px}.bw-panel.left{right:auto;left:20px}',
    '.bw-panel.h5-full{position:fixed;inset:0;width:100%;max-width:none;height:100%;max-height:none;border-radius:0 !important;display:flex}',
    '.bw-panel.h5-drawer{position:fixed;left:0;right:0;bottom:0;top:auto;width:100%;max-width:none;height:82vh;max-height:none;border-radius:16px 16px 0 0;display:flex}',
    '.bw-panel.h5-full .bw-close,.bw-panel.h5-drawer .bw-close{display:none}.bw-panel[class*=h5-] .bw-input{font-size:16px}.bw-panel[class*=h5-] .bw-form{padding-bottom:max(10px,env(safe-area-inset-bottom))}',
    '.bw-fb{align-self:flex-start;display:flex;gap:4px;margin:-4px 0 2px 4px}.bw-fb button{border:1px solid #e3e8e5;background:#fff;border-radius:6px;padding:0 6px;cursor:pointer;font-size:13px;line-height:20px;opacity:.7}.bw-fb button:hover{opacity:1}.bw-fb button.on{opacity:1;border-color:#6558d9;background:#eef}',
    '.bw-widget{align-self:flex-start;max-width:92%;background:#fff;border:1px solid #e3e8e5;border-radius:10px;padding:10px;display:grid;gap:6px;font-size:13px}',
    '.bw-widget strong{font-size:14px}.bw-widget small{color:#667}.bw-w-tags span{display:inline-block;margin-right:4px;padding:0 6px;border-radius:99px;background:#eef}',
    '.bw-w-price{font-weight:700;color:#d33}.bw-w-price del{margin-left:6px;color:#889;font-weight:400}',
    '.bw-w-btn{justify-self:start;border:0;border-radius:6px;padding:4px 12px;color:#fff;cursor:pointer;font:inherit}',
    '.bw-w-grid{display:flex;flex-wrap:wrap;gap:4px}.bw-w-grid button{border:1px solid #cfd8d3;border-radius:6px;background:#fff;padding:3px 8px;cursor:pointer;font:inherit}',
    '.bw-w-grid button[disabled]{opacity:.4;cursor:default}.bw-w-grid button.sel{border-color:#6558d9;background:#eef}',
    '.bw-widget table{border-collapse:collapse;width:100%}.bw-widget th,.bw-widget td{padding:3px 6px;border-bottom:1px solid #e3e8e5;text-align:left;font-weight:400}',
    '.bw-w-summary{margin:0;padding:6px 8px;border-radius:6px;background:#eef;line-height:1.5}.bw-w-foot{color:#889;font-size:11.5px;line-height:1.5}',
    '.bw-w-member{display:grid;gap:3px}.bw-w-member h4{display:flex;flex-wrap:wrap;gap:2px 8px;align-items:baseline;margin:4px 0 0;font-size:13px}.bw-w-member h4 span{color:#889;font-size:11.5px;font-weight:400}',
    '.bw-w-member table{font-size:12px}.bw-w-member thead th{color:#889}.bw-w-member tfoot th,.bw-w-member tfoot td{border-bottom:0;font-weight:600}',
    '.bw-w-total{display:flex;justify-content:space-between;align-items:baseline;margin:2px 0 0;padding:6px 8px;border-radius:6px;color:#fff}.bw-w-total b{font-size:15px}',
    '.bw-suggest{align-self:flex-start;display:flex;flex-direction:column;align-items:flex-start;gap:6px;max-width:92%}',
    '.bw-suggest button{border:1px solid #cfd8d3;background:#fff;border-radius:16px;padding:6px 12px;cursor:pointer;font:inherit;text-align:left;color:inherit}',
    '.bw-suggest button:hover{background:#f0f2f0}',
    '.bw-panel.dark .bw-suggest button{background:#1c1c22;border-color:#33333b}.bw-panel.dark .bw-suggest button:hover{background:#262630}',
    '.bw-sources{align-self:flex-start;max-width:92%;font-size:12px;color:#667}.bw-sources summary{cursor:pointer}.bw-sources ul{margin:5px 0 0;padding-left:18px}.bw-sources li{margin:2px 0}.bw-panel.dark .bw-sources{color:#aab}',
    '.bw-widget .rec{background:#eef}.bw-widget ol{margin:0;padding-left:16px}.bw-widget li.done{color:#222}.bw-widget li{color:#889}.bw-widget li.cur{color:#6558d9;font-weight:600}',
  ].join('')

  var fab = el('button', 'bw-fab', '💬')
  fab.setAttribute('aria-label', 'Open chat')
  var panel = el('div', 'bw-panel')
  panel.setAttribute('role', 'dialog')
  var head = el('div', 'bw-head')
  var title = el('span', '', '在线客服')
  var close = el('button', 'bw-close', '×')
  close.setAttribute('aria-label', 'Close chat')
  head.appendChild(title)
  head.appendChild(close)
  var list = el('div', 'bw-list')
  var form = el('form', 'bw-form')
  var input = el('textarea', 'bw-input')
  input.rows = 1
  input.placeholder = '输入消息…'
  var send = el('button', 'bw-send', '发送')
  send.type = 'submit'
  form.appendChild(input)
  form.appendChild(send)
  panel.appendChild(head)
  panel.appendChild(list)
  panel.appendChild(form)
  root.appendChild(style)
  root.appendChild(fab)
  root.appendChild(panel)

  function paint() {
    fab.style.background = color
    head.style.background = color
    send.style.background = color
    Array.prototype.forEach.call(list.querySelectorAll('.bw-msg.user'), function (node) { node.style.background = color })
  }

  function addMessage(kind, text) {
    var node = el('div', 'bw-msg ' + kind, text)
    if (kind === 'user') node.style.background = color
    list.appendChild(node)
    list.scrollTop = list.scrollHeight
    return node
  }

  // -- AI-generated label (T-131): China-region tenants must show it on every model-written reply. -----------------------------------------

  function aiLabelText() {
    var label = settings.ai_label
    if (!label) return ''
    return /^zh/i.test(navigator.language || '') ? label.zh : label.en || label.zh
  }

  function addAiLabel(reply) {
    var text = aiLabelText()
    if (!text) return
    var corner = settings.ai_label.position === 'bubble_corner'
    var tag = el('div', 'bw-ai-tag' + (corner ? ' corner' : ''), text)
    if (corner) list.insertBefore(tag, reply); else list.insertBefore(tag, reply.nextSibling)
  }

  // -- Feedback (T-080): 赞 / 踩 on one reply; choosing the same one again takes it back. ----------------------------------------------------

  async function sendFeedback(messageId, value) {
    var current = await ensureSession()
    var response = await fetch(apiBase + '/v1/widget/messages/' + encodeURIComponent(messageId) + '/feedback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + current.token },
      body: JSON.stringify({ value: value }),
    })
    if (!response.ok) throw new Error('feedback failed')
  }

  function addFeedback(messageId) {
    var row = el('div', 'bw-fb')
    var chosen = null
    var up = el('button', '', '👍')
    var down = el('button', '', '👎')
    up.type = down.type = 'button'
    up.setAttribute('aria-label', 'Helpful')
    down.setAttribute('aria-label', 'Not helpful')
    function choose(value) {
      var next = chosen === value ? null : value
      sendFeedback(messageId, next).then(function () {
        chosen = next
        up.classList.toggle('on', chosen === 'up')
        down.classList.toggle('on', chosen === 'down')
        up.setAttribute('aria-pressed', String(chosen === 'up'))
        down.setAttribute('aria-pressed', String(chosen === 'down'))
      }).catch(function () { /* the rating is a convenience: a failure must not disturb the conversation */ })
    }
    up.addEventListener('click', function () { choose('up') })
    down.addEventListener('click', function () { choose('down') })
    row.appendChild(up)
    row.appendChild(down)
    list.appendChild(row)
  }

  // -- Components (T-059): rendered from the widgets of a reply. Every value is set with textContent, never as markup. --------------------

  function safeUrl(value) {
    try { var url = new URL(String(value)); return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : null } catch (e) { return null }
  }
  function str(value) { return value === null || value === undefined ? '' : typeof value === 'object' ? JSON.stringify(value) : String(value) }
  function arr(value) { return Array.isArray(value) ? value : [] }
  function obj(value) { return value && typeof value === 'object' && !Array.isArray(value) ? value : {} }

  function renderWidget(widget, onEvent) {
    var data = obj(widget.data)
    var box = el('div', 'bw-widget')
    box.setAttribute('data-component', str(widget.tag))
    function button(label, className, handler) {
      var b = el('button', className, str(label))
      b.type = 'button'
      b.addEventListener('click', handler)
      return b
    }
    if (widget.type === 'card') {
      var tags = el('div', 'bw-w-tags')
      arr(data.tags).forEach(function (tag) { tags.appendChild(el('span', '', str(tag))) })
      box.appendChild(tags)
      box.appendChild(el('strong', '', str(data.name)))
      box.appendChild(el('small', '', str(data.subtitle)))
      var price = el('div', 'bw-w-price', str(data.price))
      if (data.originalPrice !== undefined) price.appendChild(el('del', '', str(data.originalPrice)))
      box.appendChild(price)
      box.appendChild(el('small', '', '★ ' + str(data.rating) + ' · ' + str(data.stock)))
      var action = obj(data.action)
      if (action.label !== undefined) {
        var go = button(action.label, 'bw-w-btn', function () {
          var url = safeUrl(action.url)
          if (url) window.open(url, '_blank', 'noopener')
          onEvent(widget.tag, 'open', { url: url }, str(action.label))
        })
        go.style.background = color
        box.appendChild(go)
      }
    } else if (widget.type === 'comparison') {
      box.appendChild(el('strong', '', str(data.title)))
      var table = el('table')
      var products = arr(data.products).map(obj)
      var headRow = el('tr')
      headRow.appendChild(el('th'))
      products.forEach(function (p) { var th = el('th', p.recommended ? 'rec' : '', str(p.name) + (p.recommended ? ' ★' : '')); headRow.appendChild(th) })
      table.appendChild(headRow)
      arr(data.features).forEach(function (feature, row) {
        var tr = el('tr')
        tr.appendChild(el('th', '', str(feature)))
        products.forEach(function (p) { tr.appendChild(el('td', p.recommended ? 'rec' : '', str(arr(p.values)[row]))) })
        table.appendChild(tr)
      })
      box.appendChild(table)
      if (str(data.summary)) box.appendChild(el('p', 'bw-w-summary', str(data.summary)))
      if (str(data.footnote)) box.appendChild(el('small', 'bw-w-foot', str(data.footnote)))
    } else if (widget.type === 'proposal') {
      var zh = !navigator.language || navigator.language.toLowerCase().indexOf('zh') === 0
      var L = zh
        ? { kind: '险种', product: '产品', coverage: '保额', premium: '年交保费', subtotal: '小计', total: '家庭年交保费合计', age: function (n) { return n + ' 岁' } }
        : { kind: 'Cover', product: 'Product', coverage: 'Sum insured', premium: 'Annual premium', subtotal: 'Subtotal', total: 'Total annual premium', age: function (n) { return 'age ' + n } }
      box.appendChild(el('strong', '', str(data.title)))
      if (str(data.subtitle)) box.appendChild(el('small', '', str(data.subtitle)))
      arr(data.members).map(obj).forEach(function (member) {
        var sec = el('div', 'bw-w-member')
        var head = el('h4')
        head.appendChild(el('b', '', str(member.name)))
        var meta = [member.role !== undefined ? str(member.role) : '', member.age !== undefined ? L.age(str(member.age)) : ''].filter(Boolean).join(' · ')
        if (meta) head.appendChild(el('span', '', meta))
        sec.appendChild(head)
        var mt = el('table')
        var thead = el('thead')
        var hr = el('tr')
        ;[L.kind, L.product, L.coverage, L.premium].forEach(function (label) { hr.appendChild(el('th', '', label)) })
        thead.appendChild(hr)
        mt.appendChild(thead)
        var tbody = el('tbody')
        arr(member.items).map(obj).forEach(function (item) {
          var tr = el('tr')
          tr.appendChild(el('th', '', str(item.kind)))
          tr.appendChild(el('td', '', str(item.product)))
          tr.appendChild(el('td', '', str(item.coverage)))
          tr.appendChild(el('td', '', str(item.premium)))
          tbody.appendChild(tr)
        })
        mt.appendChild(tbody)
        if (member.subtotal !== undefined) {
          var tfoot = el('tfoot')
          var fr = el('tr')
          var fh = el('th', '', L.subtotal)
          fh.setAttribute('colspan', '3')
          fr.appendChild(fh)
          fr.appendChild(el('td', '', str(member.subtotal)))
          tfoot.appendChild(fr)
          mt.appendChild(tfoot)
        }
        sec.appendChild(mt)
        box.appendChild(sec)
      })
      var total = el('p', 'bw-w-total')
      total.style.background = color
      total.appendChild(el('span', '', L.total))
      total.appendChild(el('b', '', str(data.total)))
      box.appendChild(total)
      if (str(data.summary)) box.appendChild(el('p', 'bw-w-summary', str(data.summary)))
      if (str(data.footnote)) box.appendChild(el('small', 'bw-w-foot', str(data.footnote)))
      var planAction = obj(data.action)
      if (planAction.label !== undefined) {
        var planGo = button(planAction.label, 'bw-w-btn', function () {
          var planUrl = safeUrl(planAction.url)
          if (planUrl) window.open(planUrl, '_blank', 'noopener')
          onEvent(widget.tag, 'open', { url: planUrl }, str(planAction.label))
        })
        planGo.style.background = color
        box.appendChild(planGo)
      }
    } else if (widget.type === 'timeline') {
      box.appendChild(el('strong', '', str(data.orderNo) + ' · ' + str(data.status)))
      box.appendChild(el('small', '', str(data.carrier) + ' ' + str(data.trackingNo) + ' · ' + str(data.eta)))
      var steps = arr(data.steps).map(obj)
      var current = steps.findIndex(function (s) { return s.done !== true })
      var ol = el('ol')
      steps.forEach(function (step, index) {
        ol.appendChild(el('li', step.done === true ? 'done' : index === current ? 'cur' : '', str(step.label) + ' ' + str(step.time) + (step.location ? ' · ' + str(step.location) : '')))
      })
      box.appendChild(ol)
    } else if (widget.type === 'form') {
      var chosen = { date: data.selectedDate, time: data.selectedSlot }
      box.appendChild(el('strong', '', str(data.title)))
      box.appendChild(el('small', '', str(data.service)))
      var dates = el('div', 'bw-w-grid')
      var slots = el('div', 'bw-w-grid')
      function pick(group, key, value, node) {
        Array.prototype.forEach.call(group.children, function (c) { c.classList.remove('sel') })
        node.classList.add('sel')
        chosen[key] = value
      }
      arr(data.dates).map(obj).forEach(function (d) {
        var b = button(str(d.weekday) + ' ' + str(d.date), d.date === chosen.date ? 'sel' : '', function () { pick(dates, 'date', d.date, b) })
        b.disabled = d.available !== true
        dates.appendChild(b)
      })
      arr(data.slots).map(obj).forEach(function (sl) {
        var b = button(str(sl.time), sl.time === chosen.time ? 'sel' : '', function () { pick(slots, 'time', sl.time, b) })
        b.disabled = sl.available !== true
        slots.appendChild(b)
      })
      box.appendChild(dates)
      box.appendChild(slots)
      var confirm = button(data.confirmLabel || '确认', 'bw-w-btn', function () { onEvent(widget.tag, 'confirm', { date: chosen.date, time: chosen.time }, str(data.confirmLabel || '确认')) })
      confirm.style.background = color
      box.appendChild(confirm)
    } else {
      box.appendChild(el('strong', '', str(data.title || widget.name)))
    }
    return box
  }

  // -- Experience (T-042 / T-044): what the published channel froze, applied to this page. -----------------------------------------------

  var settings = {}
  function applyExperience(config) {
    settings = config || {}
    color = settings.primary_color || color
    if (typeof settings.radius === 'number') panel.style.borderRadius = settings.radius + 'px'
    var dark = settings.theme === 'dark' || (settings.theme === 'auto' && window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches)
    panel.classList.toggle('dark', Boolean(dark))
    if (settings.entry === 'bottom-left') { fab.classList.add('left'); panel.classList.add('left') }
    if (h5Target) {
      fab.style.display = 'none'
      panel.classList.add(settings.entry === 'drawer' ? 'h5-drawer' : 'h5-full')
      if (settings.entry !== 'drawer') panel.style.borderRadius = '0'
    }
  }

  // “表格” switched off: a Markdown table becomes lines of ``column：value`` (the same rule as the server's text fallback).
  function tablesToLists(text) {
    var lines = String(text).split('\n'), out = [], header = null
    var row = /^\s*\|.*\|\s*$/, rule = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/
    function cells(line) { return line.trim().replace(/^\||\|$/g, '').split('|').map(function (c) { return c.trim() }) }
    for (var i = 0; i < lines.length; i++) {
      var line = lines[i]
      if (header === null && row.test(line) && i + 1 < lines.length && rule.test(lines[i + 1])) { header = cells(line); continue }
      if (header !== null && rule.test(line)) continue
      if (header !== null && row.test(line)) { out.push('- ' + cells(line).map(function (c, n) { return (header[n] || '') + '：' + c }).join('；')); continue }
      header = null
      out.push(line)
    }
    return out.join('\n')
  }
  function shown(text) { return settings.tables === false ? tablesToLists(text) : text }
  function allowed(widget) {
    if (widget.type === 'form') return settings.forms !== false
    return settings.cards !== false
  }

  function renderSources(citations) {
    if (!settings.show_sources || !citations.length) return
    var zh = !navigator.language || /^zh/i.test(navigator.language)
    var details = el('details', 'bw-sources')
    details.appendChild(el('summary', '', zh ? '引用来源（' + citations.length + '）' : 'Sources (' + citations.length + ')'))
    var items = el('ul')
    citations.forEach(function (citation) {
      var base = str(citation.knowledge_base)
      var title = str(citation.document_title)
      items.appendChild(el('li', '', [base, title].filter(Boolean).join(' · ')))
    })
    details.appendChild(items)
    list.appendChild(details)
  }

  // The agent's suggested questions, offered once under the welcome text of an empty conversation; a click sends one, then they go away.
  function showSuggestions(questions) {
    var texts = questions.map(str).filter(Boolean).slice(0, 4)
    if (!texts.length || settings.quick_replies === false) return
    var box = el('div', 'bw-suggest')
    texts.forEach(function (text) {
      var choice = el('button', '', text)
      choice.type = 'button'
      choice.addEventListener('click', function () { box.remove(); converse(text, { message: text }) })
      box.appendChild(choice)
    })
    list.appendChild(box)
    list.scrollTop = list.scrollHeight
    suggestions = box
  }
  var suggestions = null

  var started = false
  async function open() {
    panel.classList.add('open')
    input.focus()
    if (started) return
    started = true
    try {
      var current = await ensureSession()
      applyExperience(current.config)
      title.textContent = current.config.assistant_name || title.textContent
      paint()
      addMessage('bot', current.config.welcome)
      showSuggestions(arr(current.config.suggested_questions))
    } catch (error) {
      started = false
      addMessage('err', error.message)
    }
  }
  function hide() { panel.classList.remove('open') }

  fab.addEventListener('click', function () { if (panel.classList.contains('open')) hide(); else open() })
  close.addEventListener('click', hide)
  input.addEventListener('keydown', function (event) {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event('submit', { cancelable: true })) }
  })
  // One turn: ``request`` is {message} or {event}; ``label`` is what the visitor sees as their own bubble.
  async function converse(label, request) {
    if (busy) return
    busy = true
    send.disabled = true
    addMessage('user', label)
    var reply = addMessage('bot', '…')
    addAiLabel(reply)
    var received = ''
    try {
      await streamChat(request, {
        delta: function (piece) {
          received += piece
          if (settings.streaming === false) return // “流式输出” off: the reply is shown once it is complete
          reply.textContent = shown(received)
          list.scrollTop = list.scrollHeight
        },
        done: function (full, widgets, messageId, citations) {
          var finalText = full || received
          if (finalText) reply.textContent = shown(finalText); else if (widgets.length) reply.remove()
          widgets.filter(allowed).forEach(function (widget) {
            list.appendChild(renderWidget(widget, function (tag, action, data, text) { converse(text, { event: { tag: tag, action: action, data: data } }) }))
          })
          renderSources(citations)
          if (messageId) addFeedback(messageId)
          list.scrollTop = list.scrollHeight
        },
      })
    } catch (error) {
      reply.remove()
      addMessage('err', error.message)
    } finally {
      busy = false
      send.disabled = false
      input.focus()
    }
  }

  form.addEventListener('submit', function (event) {
    event.preventDefault()
    var text = input.value.trim()
    if (!text || busy) return
    input.value = ''
    if (suggestions) { suggestions.remove(); suggestions = null }
    converse(text, { message: text })
  })

  document.body.appendChild(host)
  window.ZhiDeckWidget = { open: open, close: hide, version: 7 }
  window.BeeWorkWidget = window.ZhiDeckWidget // Deprecated alias.
  if (h5Target) open() // an H5 page is the conversation itself
})()
