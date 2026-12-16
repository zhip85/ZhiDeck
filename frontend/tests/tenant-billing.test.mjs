import assert from 'node:assert/strict'
import { mkdtemp, rm } from 'node:fs/promises'
import { join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { after, afterEach, before, beforeEach, test } from 'node:test'
import { JSDOM } from 'jsdom'
import { build } from 'vite'

process.env.NODE_ENV = 'development'

const tenant = '/api/v1/platform/tenants/sample'
const detailPath = '/platform/tenants/sample'
const overview = {
  tenant: { name: 'Workplace', plan: 'professional', region: 'china', status: 'active', available_actions: [] },
  profile: { code: 'WORKPLACE' },
  visited_statuses: ['active'],
  usage: { month: '2026-12', points_used: 205000, points_quota: 200000, seats_used: 10, seats_limit: 10,
    portal: { mode: 'active', seats: 200 } },
  health: { portal_assigned: 220 },
}
const subscription = {
  plan_code: 'professional', plan_version: 2, billing_cycle: 'yearly', renews_at: '2027-06-30T23:59:59Z',
  quotas: { seats: 10, monthly_points: 200000 },
  entitlements: { memory: 'short_long', handoff: true, channels: 'unexpected_value', environments: 'production_only' },
  portal: { mode: 'active', seats: 200, overage: 'grace_5' },
  addons: {},
}
const plans = [{ code: 'professional', name: '专业版', latest_version: 2,
  versions: [{ version: 2, entitlements: subscription.entitlements }] }]
const nativeFetch = globalThis.fetch
let outDir
let react
let createRoot
let router
let i18n
let TenantDetailPage
let dom
let root

before(async () => {
  outDir = await mkdtemp(resolve('node_modules/.tenant-billing-'))
  await build({
    logLevel: 'error',
    build: {
      ssr: true, outDir,
      rollupOptions: {
        input: { detail: resolve('src/pages/platform/TenantDetailPage.tsx'), i18n: resolve('src/i18n/index.ts') },
        output: { entryFileNames: '[name].mjs' },
      },
    },
  })
})

beforeEach(async () => {
  dom = new JSDOM('<main></main>', { url: `https://console.example.test${detailPath}` })
  Object.assign(globalThis, {
    window: dom.window,
    document: dom.window.document,
    HTMLElement: dom.window.HTMLElement,
    requestAnimationFrame: (callback) => callback(),
    IS_REACT_ACT_ENVIRONMENT: true,
  })
  react = await import('react')
  createRoot = (await import('react-dom/client')).createRoot
  router = await import('react-router-dom')
  i18n = (await import(pathToFileURL(join(outDir, 'i18n.mjs')).href)).default
  TenantDetailPage = (await import(pathToFileURL(join(outDir, 'detail.mjs')).href)).TenantDetailPage
  await i18n.changeLanguage('zh-CN')
  root = createRoot(document.querySelector('main'))
})

afterEach(async () => {
  await react.act(() => root.unmount())
  globalThis.fetch = nativeFetch
  dom.window.close()
})

after(async () => {
  if (outDir) await rm(outDir, { recursive: true, force: true })
})

async function open(tab, respond = () => undefined) {
  globalThis.fetch = async (url, options) => {
    const response = respond(url, options)
    if (response) return response
    if (options.method === 'POST') throw Error(`Unexpected write to ${url}`)
    if (url === `${tenant}/overview`) return Response.json(overview)
    if (url === '/api/v1/platform/industries') return Response.json([])
    if (url === '/api/v1/platform/plans') return Response.json(plans)
    if (url === `${tenant}/subscription`) return Response.json(subscription)
    throw Error(`Unexpected request to ${url}`)
  }
  const { createElement, act } = react
  await act(async () => root.render(createElement(router.MemoryRouter, {
    key: tab,
    initialEntries: [`${detailPath}?tab=${tab}`],
  }, createElement(TenantDetailPage, { tenantId: 'sample' }))))
}

const click = (node) => react.act(async () => node.click())
const tab = (name) => [...document.querySelectorAll('nav button')].find((node) => node.textContent === name)
const submit = () => document.querySelector('.tenant-subscription-form button[type=submit]')
const billing = () => document.querySelector('.tenant-billing-stack')
const responseError = (status, detail, code) => Response.json({ detail, code }, { status })

test('usage deep link distinguishes overage, capacity and assigned seats in both languages', async () => {
  await open('usage')
  const cards = () => [...document.querySelectorAll('.tenant-usage-card')].map((node) => node.textContent)
  assert.match(cards()[0], /已超额.*205,000.*102.5%/)
  assert.match(cards()[1], /控制台席位.*已达上限.*10/)
  assert.match(cards()[2], /AI 门户已分配席位.*仅显示分配量.*按月活跃.*220.*月活计费上限 200/)
  assert.match(billing().textContent, /账单.*尚未接入/)
  assert.equal(document.querySelector('progress').value, 1)
  await react.act(async () => i18n.changeLanguage('en'))
  assert.match(cards()[0], /Over limit/)
  assert.match(cards()[2], /Assignments only.*Monthly active/)
})

test('displays live unlimited and zero-capacity statuses without a misleading progress bar', async () => {
  await open('usage', (url) => url === `${tenant}/overview` && Response.json({
    ...overview,
    usage: { ...overview.usage, seats_used: 0, seats_limit: 0, portal: { mode: 'unlimited', seats: null } },
  }))
  assert.match(billing().textContent, /已达上限.*0\s*\/\s*0/)
  assert.match(billing().textContent, /不限额.*全员不限/)
  assert.equal(document.querySelectorAll('progress').length, 1)
})

test('localizes plan values and retains the contract draft across tabs and immediate add-on writes', async () => {
  const writes = []
  await open('subscription', (url, options) => {
    if (url !== `${tenant}/subscription` || options.method !== 'POST') return
    const body = JSON.parse(options.body)
    writes.push(body)
    return Response.json({ ...subscription, addons: { extra_points: true } })
  })
  assert.match(billing().textContent, /年付.*长期记忆.*未识别.*仅生产环境/)
  assert.doesNotMatch(billing().textContent, /short_long|unexpected_value|production_only/)
  assert.equal(submit().disabled, true)
  const mode = document.querySelectorAll('.tenant-subscription-form select')[1]
  await react.act(async () => {
    mode.value = 'unlimited'
    mode.dispatchEvent(new window.Event('change', { bubbles: true }))
  })
  assert.equal(submit().disabled, false)
  await click(tab('用量与账单'))
  assert.equal(mode.closest('[hidden]').hidden, true)
  await click(tab('订阅与权益'))
  assert.equal(mode.value, 'unlimited')
  await click(document.querySelector('.tenant-addon-grid input'))
  assert.equal(writes.length, 1)
  assert.deepEqual(writes[0], {
    plan_code: 'professional', version: 2, seats: 10, addons: ['extra_points'],
    billing_cycle: 'yearly', portal_mode: 'active', portal_seats: 200,
    portal_overage: 'grace_5', confirm_overages: false,
  })
  assert.equal(mode.value, 'unlimited')
  assert.equal(document.querySelector('.tenant-addon-grid input').checked, true)
  assert.match(billing().textContent, /未保存/)
})

test('localizes server overages, preserves the draft on cancellation, and sends the confirmed change', async () => {
  const writes = []
  await open('subscription', (url, options) => {
    if (url !== `${tenant}/subscription` || options.method !== 'POST') return
    const body = JSON.parse(options.body)
    writes.push(body)
    return body.confirm_overages
      ? Response.json({ ...subscription, portal: { mode: 'unlimited', seats: null, overage: null } })
      : responseError(409, '变更后超出配额，请确认：monthly_points: 205000 > 200000；seats: 11 > 10', 'subscription.confirm_overages')
  })
  const mode = document.querySelectorAll('.tenant-subscription-form select')[1]
  await react.act(async () => {
    mode.value = 'unlimited'
    mode.dispatchEvent(new window.Event('change', { bubbles: true }))
  })
  await click(submit())
  const dialog = () => document.querySelector('[role=alertdialog]')
  assert.match(dialog().textContent, /月度点数：已用 205,000，变更后上限 200,000.*控制台席位/s)
  assert.doesNotMatch(dialog().textContent, /monthly_points|seats/)
  await click(dialog().querySelector('.secondary-button'))
  assert.equal(dialog(), null)
  assert.equal(mode.value, 'unlimited')
  await click(submit())
  await click(dialog().querySelector('.primary-button'))
  assert.deepEqual(writes.map((body) => body.confirm_overages), [false, false, true])
  assert.deepEqual(writes[2], { ...writes[1], confirm_overages: true })
  assert.equal('renews_at' in writes[2], false)
  assert.equal('addons' in writes[2], false)
  assert.equal(submit().disabled, true)
})

test('retry recovers a subscription read failure and a denied read has no save controls', async () => {
  let requests = 0
  await open('subscription', (url) => {
    if (url === `${tenant}/subscription` && ++requests === 1) return responseError(503, '读取失败', 'error')
  })
  assert.match(document.querySelector('[role=alert]').textContent, /读取失败/)
  await click(document.querySelector('[role=alert] button'))
  assert.ok(submit())
  await open('usage')
  globalThis.fetch = async (url) => url === `${tenant}/subscription`
    ? responseError(403, '无权读取', 'forbidden')
    : Response.json(url === `${tenant}/overview` ? overview : plans)
  await click(tab('订阅与权益'))
  assert.match(document.querySelector('[role=alert]').textContent, /仅平台管理员可管理订阅/)
  assert.equal(document.querySelector('[role=alert] button'), null)
  assert.equal(submit(), null)
})

test('keeps edited fields available after a rejected submission and blocks duplicate requests while saving', async () => {
  let release
  let writes = 0
  await open('subscription', (url, options) => {
    if (url !== `${tenant}/subscription` || options.method !== 'POST') return
    writes++
    return new Promise((resolve) => { release = resolve })
  })
  const date = document.querySelector('.tenant-subscription-form input[type=date]')
  await react.act(async () => {
    Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set.call(date, '2027-06-01')
    date.dispatchEvent(new window.Event('input', { bubbles: true }))
  })
  await click(submit())
  assert.equal(submit().disabled, true)
  assert.match(billing().textContent, /正在保存订阅/)
  await click(submit())
  assert.equal(writes, 1)
  await react.act(async () => release(responseError(422, '到期日不能早于合同开始日期', 'subscription.invalid_expiry')))
  assert.equal(submit().disabled, false)
  assert.equal(date.value, '2027-06-01')
  assert.match(document.querySelector('[role=alert]').textContent, /到期日不能早于合同开始日期/)
})

const toaMount = { app_status: 'active', enabled: true, bound: true, row_version: 3 }
const devautoMount = { app_status: 'active', enabled: true, bound: false, row_version: 4 }

const openApps = async (writes, toa, devauto, overrides) => {
  await open('app-management', (url, options) => {
    if (options.method === 'PUT') {
      const app = url.endsWith('/app-management/toa') ? 'toa' : 'devauto'
      const body = JSON.parse(options.body)
      writes.push(body)
      const base = overrides?.[app] ?? (app === 'toa' ? (toa ?? toaMount) : (devauto ?? devautoMount))
      return Response.json({ ...base, enabled: body.enabled, row_version: body.row_version })
    }
    if (url === `${tenant}/app-management/toa`) return Response.json(toa ?? toaMount)
    if (url === `${tenant}/app-management/devauto`) return Response.json(devauto ?? devautoMount)
    return undefined
  })
}

const appRow = (name) => [...document.querySelectorAll('.app-management-row')].find((node) => node.querySelector('h3')?.textContent === name)

const appPanel = () => document.querySelector('.app-management-panel')

const clickRowButton = async (name, selector) => {
  const row = appRow(name)
  await click(row.querySelector(selector))
}

test('app-management tab lists both installed apps without the marketplace catalog', async () => {
  const writes = []
  await openApps(writes)
  assert.match(appPanel().textContent, /已装应用/)
  assert.ok(appRow('ToA 应用'))
  assert.ok(appRow('DevAuto 应用'))
  assert.match(appRow('ToA 应用').textContent, /ToA 机构已绑定/)
  assert.equal(appPanel().querySelector('a[href*="marketplace"]'), null)
})

test('app-management entries deep link metrics and configuration for enabled apps', async () => {
  const writes = []
  await openApps(writes)
  assert.match(appRow('ToA 应用').querySelector('a[href="/app-management/toa"]').textContent, /配置与指标/)
  assert.match(appRow('DevAuto 应用').querySelector('a[href="/portal/devauto"]').textContent, /打开派单控制台/)
})

test('unified list enables DevAuto with row_version and disables it after confirmation', async () => {
  const writes = []
  await openApps(writes, toaMount, { app_status: 'active', enabled: false, bound: false, row_version: 5 })
  await clickRowButton('DevAuto 应用', '.primary-button')
  assert.deepEqual(writes, [{ enabled: true, row_version: 5 }])
  assert.match(appRow('DevAuto 应用').textContent, /已启用 DevAuto/)
  await clickRowButton('DevAuto 应用', '.secondary-button')
  const dialog = () => document.querySelector('[role=alertdialog]')
  assert.ok(dialog())
  await click(dialog().querySelector('.primary-button'))
  assert.deepEqual(writes[1], { enabled: false, row_version: 5 })
})

test('ToA retry binding sends the binding retry flag', async () => {
  const writes = []
  await openApps(writes, { app_status: 'active', enabled: true, bound: false, row_version: 3 })
  await clickRowButton('ToA 应用', '.primary-button')
  assert.deepEqual(writes, [{ enabled: true, retry_binding: true, row_version: 3 }])
})

test('unregistered app shows the registration hint without action buttons', async () => {
  const writes = []
  await openApps(writes, toaMount, { app_status: 'unregistered', enabled: false, bound: false, row_version: 0 })
  assert.match(appRow('DevAuto 应用').textContent, /首次启用时将自动注册 DevAuto/)
  assert.equal(appRow('DevAuto 应用').querySelector('button'), null)
})
