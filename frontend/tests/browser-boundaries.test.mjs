import assert from 'node:assert/strict'
import { mkdtemp, rm } from 'node:fs/promises'
import { join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { after, afterEach, before, beforeEach, test } from 'node:test'
import { JSDOM } from 'jsdom'
import { build } from 'vite'

let outDir
let dom
let api
let preferences

before(async () => {
  outDir = await mkdtemp(resolve('node_modules/.browser-boundaries-'))
  await build({
    logLevel: 'error',
    build: {
      ssr: true,
      outDir,
      rollupOptions: {
        input: { api: resolve('src/api.ts'), preferences: resolve('src/browserStorage.ts') },
        output: { entryFileNames: '[name].mjs' },
      },
    },
  })
})

const nativeEvent = globalThis.Event
const nativeFetch = globalThis.fetch

beforeEach(async () => {
  dom = new JSDOM('', { url: 'https://console.example.test/' })
  globalThis.document = dom.window.document
  globalThis.window = dom.window
  globalThis.localStorage = dom.window.localStorage
  globalThis.Event = dom.window.Event
  globalThis.fetch = async () => { throw new Error('Unexpected fetch') }
  api = await import(pathToFileURL(join(outDir, 'api.mjs')).href)
  preferences = await import(pathToFileURL(join(outDir, 'preferences.mjs')).href)
  api.setCurrentEnvironment(null)
})

afterEach(() => {
  globalThis.Event = nativeEvent
  globalThis.fetch = nativeFetch
  dom?.window.close()
})

after(async () => {
  if (outDir) await rm(outDir, { recursive: true, force: true })
})

function captureFetch(context, respond = () => Response.json({ ok: true })) {
  return context.mock.method(globalThis, 'fetch', async (...args) => respond(...args))
}

test('prefers the current CSRF cookie and decodes its value', () => {
  document.cookie = 'beework_csrf=old'
  document.cookie = 'zhideck_csrf=new%3Dvalue'
  assert.equal(api.readCsrfToken(), 'new=value')
})

test('falls back to the legacy CSRF cookie', () => {
  document.cookie = 'beework_csrf=old'
  assert.equal(api.readCsrfToken(), 'old')
})

test('ignores unrelated cookies', () => {
  document.cookie = 'other_zhideck_csrf=unrelated'
  assert.equal(api.readCsrfToken(), undefined)
})

test('attaches CSRF, tenant and environment context to a JSON write', async (context) => {
  const fetch = captureFetch(context)
  document.cookie = 'zhideck_csrf=test-token'
  api.setCurrentEnvironment('staging')
  const path = '/api/v1/example'
  const body = JSON.stringify({ value: 'example' })

  assert.deepEqual(await api.apiRequest(path, { method: 'patch', body, credentials: 'include' }, 'tenant-a'), { ok: true })
  assert.equal(fetch.mock.callCount(), 1)
  const [url, options] = fetch.mock.calls[0].arguments
  assert.equal(url, path)
  assert.equal(options.body, body)
  assert.equal(options.credentials, 'same-origin')
  assert.deepEqual(Object.fromEntries(options.headers), {
    'content-type': 'application/json',
    'x-csrf-token': 'test-token',
    'x-environment': 'staging',
    'x-tenant-id': 'tenant-a',
  })
})

for (const method of ['GET', 'HEAD', 'OPTIONS']) {
  test(`omits the CSRF token for ${method}`, async (context) => {
    const fetch = captureFetch(context)
    document.cookie = 'zhideck_csrf=test-token'
    await api.apiRequest('/api/v1/example', { method })
    assert.equal(fetch.mock.calls[0].arguments[1].headers.has('X-CSRF-Token'), false)
  })
}

test('keeps caller headers and marks background polling', async (context) => {
  const fetch = captureFetch(context)
  api.setCurrentEnvironment('staging')
  await api.apiRequest('/api/v1/example', { headers: { 'X-Environment': 'production', Accept: 'application/json' } }, undefined, true)
  assert.deepEqual(Object.fromEntries(fetch.mock.calls[0].arguments[1].headers), {
    accept: 'application/json',
    'x-background-request': '1',
    'x-environment': 'production',
  })
})

test('a 204 response has no payload', async (context) => {
  captureFetch(context, () => new Response(null, { status: 204 }))
  assert.deepEqual(await api.apiRequestWithStatus('/api/v1/example'), { status: 204, data: undefined })
})

for (const { path, status, code, signOut } of [
  { path: '/api/v1/auth/me', status: 401, code: 'session.expired', signOut: true },
  { path: '/api/v1/auth/login', status: 401, code: 'auth.invalid_credentials', signOut: false },
  { path: '/api/v1/example', status: 403, code: 'permission.denied', signOut: false },
  { path: '/api/v1/example/missing', status: 404, code: 'error', signOut: false },
]) {
  test(`preserves a ${status} API error from ${path} and handles session expiry`, async (context) => {
    captureFetch(context, () => Response.json({ code, detail: 'API error' }, { status }))
    const unauthorized = context.mock.fn()
    window.addEventListener('beework:unauthorized', unauthorized)

    await assert.rejects(api.apiRequest(path), (error) => {
      assert.ok(error instanceof api.ApiRequestError)
      assert.equal(error.status, status)
      assert.equal(error.code, code)
      assert.equal(error.message, 'API error')
      return true
    })
    assert.equal(unauthorized.mock.callCount(), Number(signOut))
  })
}

test('shares a single custom-domain lookup across callers', async (context) => {
  const fetch = captureFetch(context, () => Response.json({ tenant_id: 'tenant-a' }))
  assert.deepEqual(await Promise.all([api.hostTenantId(), api.hostTenantId()]), ['tenant-a', 'tenant-a'])
  assert.equal(fetch.mock.callCount(), 1)
  assert.deepEqual(fetch.mock.calls[0].arguments, ['/api/v1/public/custom-domain/context', { credentials: 'same-origin' }])
})

for (const [key, value] of [
  ['activeTenant', 'tenant-a'],
  ['environments', '{"tenant-a":"staging"}'],
  ['locale', 'en'],
]) {
  test(`migrates the legacy ${key} preference`, () => {
    localStorage.setItem(`beework.${key}`, value)
    assert.equal(preferences.readPreference(key), value)
    assert.equal(localStorage.getItem(`zhideck.${key}`), value)
    assert.equal(localStorage.getItem(`beework.${key}`), null)
  })
}

test('uses the current preference when both keys exist', () => {
  localStorage.setItem('zhideck.activeTenant', 'tenant-a')
  localStorage.setItem('beework.activeTenant', 'tenant-b')
  assert.equal(preferences.readPreference('activeTenant'), 'tenant-a')
  assert.equal(localStorage.getItem('beework.activeTenant'), null)
})

test('preserves the legacy preference when migration cannot write', (context) => {
  localStorage.setItem('beework.locale', 'en')
  context.mock.method(window.Storage.prototype, 'setItem', () => { throw new window.DOMException('Storage is full', 'QuotaExceededError') })
  assert.equal(preferences.readPreference('locale'), 'en')
  assert.equal(localStorage.getItem('beework.locale'), 'en')
  assert.equal(localStorage.getItem('zhideck.locale'), null)
})

test('an explicit preference write retires the legacy key', () => {
  localStorage.setItem('beework.locale', 'en')
  preferences.writePreference('locale', 'zh-CN')
  assert.equal(localStorage.getItem('zhideck.locale'), 'zh-CN')
  assert.equal(localStorage.getItem('beework.locale'), null)
})
