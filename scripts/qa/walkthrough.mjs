// Walks every page of the console, the platform back office and the employee portal as the three QA accounts and reports what looks wrong:
// console errors, failing requests, horizontal overflow, clipped or off-screen elements, leaked i18n keys / "undefined", and a screenshot of each
// page at desktop and phone width. It does not judge usefulness; it collects evidence and text for a human or model review.
//
//   ./scripts/seed-qa.sh                                # once: the QA workspace and .local/qa-accounts.json
//   mkdir -p /tmp/qa-pw && cd /tmp/qa-pw && npm i playwright && npx playwright install chromium   # a scratch folder, not part of the product
//   NODE_PATH=/tmp/qa-pw/node_modules node scripts/qa/walkthrough.mjs [--only=platform|admin|employee] [--base=http://localhost:5173]
//
// Output: .local/qa-report/<time>/report.json, report.md, screens/*.png, text/*.txt
import { createRequire } from 'node:module'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { chromium } = require('playwright')
const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..')
const args = Object.fromEntries(process.argv.slice(2).filter((a) => a.startsWith('--')).map((a) => a.slice(2).split('=')))
const BASE = args.base ?? 'http://localhost:5173'
const accounts = JSON.parse(readFileSync(join(root, '.local/qa-accounts.json'), 'utf8'))
const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19)
const out = join(root, '.local/qa-report', stamp)
for (const dir of ['screens', 'text']) mkdirSync(join(out, dir), { recursive: true })

const VIEWPORTS = { desktop: { width: 1440, height: 900 }, phone: { width: 390, height: 844 } }
const findings = []
const pagesSeen = []

function slug(value) { return value.replace(/^\//, '').replace(/[^a-z0-9]+/gi, '_') || 'home' }

async function login(browser, who, portal = false) {
  const context = await browser.newContext({ viewport: VIEWPORTS.desktop, locale: 'zh-CN' })
  const response = await context.request.post(`${BASE}/api/v1/auth/login`, { data: { email: accounts[who].email, password: accounts[who].password } })
  if (!response.ok()) throw new Error(`login ${who}: ${response.status()} ${(await response.text()).slice(0, 200)}`)
  if (who === 'admin' || who === 'employee') await context.addInitScript((id) => { try { localStorage.setItem('zhideck.activeTenant', id) } catch { /* ignore */ } }, accounts.tenant.id)
  return context
}

async function inspect(page, role, path, label) {
  const problems = []
  const consoleErrors = []
  const failed = []
  const onConsole = (m) => { if (m.type() === 'error') consoleErrors.push(m.text().slice(0, 200)) }
  const onPageError = (e) => consoleErrors.push(`pageerror: ${String(e.message).slice(0, 200)}`)
  const onResponse = (r) => { if (r.status() >= 400 && !r.url().includes('/favicon')) failed.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`) }
  page.on('console', onConsole); page.on('pageerror', onPageError); page.on('response', onResponse)
  await page.goto(`${BASE}${path}`, { waitUntil: 'domcontentloaded' })
  await page.waitForLoadState('networkidle', { timeout: 8000 }).catch(() => undefined)
  await page.waitForTimeout(600)
  page.off('console', onConsole); page.off('pageerror', onPageError); page.off('response', onResponse)

  const metrics = await page.evaluate(() => {
    const doc = document.documentElement
    const vw = doc.clientWidth
    const label = (el) => `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : ''}${el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.') : ''}`
    const visible = (el) => { const s = getComputedStyle(el); const r = el.getBoundingClientRect(); return s.visibility !== 'hidden' && s.display !== 'none' && r.width > 0 && r.height > 0 }
    const wide = []
    const clipped = []
    for (const el of document.querySelectorAll('body *')) {
      if (!visible(el) || el.closest('.visually-hidden')) continue  // screen-reader-only text is clipped on purpose
      const r = el.getBoundingClientRect()
      const insideScroller = (() => { for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) { const o = getComputedStyle(p).overflowX; if ((o === 'auto' || o === 'scroll') && p.getBoundingClientRect().right <= vw + 2) return true } return false })()
      if (r.right > vw + 2 && getComputedStyle(el).position !== 'fixed' && !insideScroller) wide.push(label(el))  // wide content inside its own scroller is fine
      const s = getComputedStyle(el)
      if (el.scrollWidth > el.clientWidth + 2 && el.clientWidth > 0 && ['hidden', 'clip'].includes(s.overflowX) && s.textOverflow !== 'ellipsis' && !el.closest('svg')) clipped.push(label(el))
    }
    const text = document.body.innerText
    return {
      scrollWidth: doc.scrollWidth, clientWidth: vw,
      wide: [...new Set(wide)].slice(0, 6), clipped: [...new Set(clipped)].slice(0, 6),
      leakedKeys: [...new Set(text.match(/\b[a-z][a-zA-Z]+(?:\.[a-zA-Z_]+){2,}\b/g) ?? [])].filter((k) => !/\.(com|cn|org|net|io|js|css|json|png)\b/.test(k) && !/^\d/.test(k)).slice(0, 6),
      badValues: [...new Set(text.match(/\b(undefined|NaN|\[object Object\])\b/g) ?? [])],
      title: document.title, heading: (document.querySelector('h1')?.textContent ?? '').trim(), text,
      buttons: [...document.querySelectorAll('button, a.primary-button')].filter(visible).length,
    }
  })
  if (metrics.scrollWidth > metrics.clientWidth + 2) problems.push(`horizontal scroll: page is ${metrics.scrollWidth}px wide in a ${metrics.clientWidth}px window`)
  if (metrics.wide.length) problems.push(`extends past the right edge: ${metrics.wide.join(', ')}`)
  if (metrics.clipped.length) problems.push(`text/content clipped by overflow:hidden: ${metrics.clipped.join(', ')}`)
  if (metrics.leakedKeys.length) problems.push(`looks like untranslated keys: ${metrics.leakedKeys.join(', ')}`)
  if (metrics.badValues.length) problems.push(`shows ${metrics.badValues.join(', ')}`)
  if (consoleErrors.length) problems.push(`console errors: ${[...new Set(consoleErrors)].slice(0, 3).join(' | ')}`)
  const expectedMissing = failed.filter((f) => !/^40[134] /.test(f) || /\/api\/v1\/(?!auth\/me)/.test(f))
  if (expectedMissing.length) problems.push(`failed requests: ${[...new Set(expectedMissing)].slice(0, 4).join(' | ')}`)
  const file = `${role}_${label ?? slug(path)}_${page.viewportSize().width}`
  await page.screenshot({ path: join(out, 'screens', `${file}.png`), fullPage: false })
  if (page.viewportSize().width > 800) writeFileSync(join(out, 'text', `${role}_${label ?? slug(path)}.txt`), `# ${path}\n# h1: ${metrics.heading}\n\n${metrics.text}`)
  pagesSeen.push({ role, path, width: page.viewportSize().width, heading: metrics.heading, problems })
  for (const problem of problems) findings.push({ role, path, width: page.viewportSize().width, problem })
}

async function sweep(browser, context, role, paths) {
  for (const [name, viewport] of Object.entries(VIEWPORTS)) {
    const page = await context.newPage()
    await page.setViewportSize(viewport)
    for (const entry of paths) {
      const [path, label] = Array.isArray(entry) ? entry : [entry, undefined]
      if (name === 'phone' && !/^\/($|assistants$|portal$|channels$|settings$|platform$)/.test(path)) continue  // the phone width is sampled on the main pages
      try { await inspect(page, role, path, label) } catch (error) { findings.push({ role, path, width: viewport.width, problem: `could not open: ${String(error.message).slice(0, 160)}` }) }
    }
    await page.close()
  }
}

const browser = await chromium.launch()
try {
  if (!args.only || args.only === 'platform') {
    const context = await login(browser, 'platform')
    await sweep(browser, context, 'platform', ['/platform', '/platform/tenants', '/platform/models', '/platform/plans', '/platform/channel-types', '/platform/widget-templates', '/platform/glossaries', '/platform/pii-rules', '/platform/skills', '/platform/baseline', '/platform/jobs', '/platform/mail', '/platform/audit', '/platform/profile'])
    await context.close()
  }
  if (!args.only || args.only === 'admin') {
    const context = await login(browser, 'admin')
    const list = await context.request.get(`${BASE}/api/v1/assistants?limit=50`, { headers: { 'X-Tenant-ID': accounts.tenant.id } })
    const helper = (await list.json()).items.find((a) => a.name === '客服助手')
    const a = helper.id
    await sweep(browser, context, 'admin', [
      '/', '/assistants', `/assistants/${a}`, [`/assistants/${a}?tab=basics`, 'agent_basics'], [`/assistants/${a}?tab=capabilities`, 'agent_capabilities'],
      [`/assistants/${a}?tab=channels`, 'agent_channels'], [`/assistants/${a}?tab=tests`, 'agent_tests'], [`/assistants/${a}?tab=versions`, 'agent_versions'],
      [`/assistants/${a}/oc/pii`, 'oc_pii'], [`/assistants/${a}/oc/memory`, 'oc_memory'], [`/assistants/${a}/oc/glossary`, 'oc_glossary'],
      [`/assistants/${a}/oc/rewrite`, 'oc_rewrite'], [`/assistants/${a}/oc/routing`, 'oc_routing'],
      '/knowledge', '/capabilities', '/ai-portal', '/channels', '/members', '/operations', '/traces', '/conversations', '/audit', '/approvals', '/notifications',
      '/settings', '/settings/usage', '/settings/security', '/settings/api', '/settings/webhooks', '/settings/notifications', '/settings/approvals',
      '/settings/glossary', '/settings/rules', '/settings/privacy', '/profile',
    ])
    await context.close()
  }
  if (!args.only || args.only === 'employee') {
    const context = await login(browser, 'employee')
    await sweep(browser, context, 'employee', ['/portal', '/portal/search', '/portal/projects', '/portal/apps', '/portal/profile'])
    await context.close()
  }
} finally {
  await browser.close()
}

const lines = [`# QA walkthrough ${stamp}`, '', `Pages visited: ${pagesSeen.length}. Pages with findings: ${new Set(findings.map((f) => `${f.role}${f.path}@${f.width}`)).size}.`, '']
for (const f of findings) lines.push(`- **${f.role}** \`${f.path}\` (${f.width}px): ${f.problem}`)
writeFileSync(join(out, 'report.json'), JSON.stringify({ pagesSeen, findings }, null, 2))
writeFileSync(join(out, 'report.md'), lines.join('\n') + '\n')
console.log(`Report: ${out}/report.md`)
console.log(`${pagesSeen.length} page views, ${findings.length} findings`)
