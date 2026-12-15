import assert from 'node:assert/strict'
import { mkdtemp, rm } from 'node:fs/promises'
import { join, resolve } from 'node:path'
import { test } from 'node:test'
import { pathToFileURL } from 'node:url'
import { JSDOM } from 'jsdom'
import { build } from 'vite'

process.env.NODE_ENV = 'development'

test('ToA route revalidation keeps a ready binding visible for the same user and tenant', async (t) => {
  const dom = new JSDOM('<main></main>')
  const outDir = await mkdtemp(resolve('node_modules/.toa-binding-'))
  let unmount
  try {
    Object.assign(globalThis, {
      window: dom.window,
      document: dom.window.document,
      IS_REACT_ACT_ENVIRONMENT: true,
    })
    await build({
      logLevel: 'error',
      build: {
        ssr: resolve('src/pages/app-management/toaBinding.ts'),
        outDir,
        rollupOptions: { output: { entryFileNames: 'binding.mjs' } },
      },
    })
    const { act, createElement } = await import('react')
    const { createRoot } = await import('react-dom/client')
    const { useToABinding, TOA_MOUNT_API } = await import(pathToFileURL(join(outDir, 'binding.mjs')).href)
    const container = document.querySelector('main')
    const root = createRoot(container)
    unmount = () => act(() => root.unmount())

    const requests = []
    t.mock.method(globalThis, 'fetch', (url, options) => {
      assert.equal(url, TOA_MOUNT_API)
      return new Promise((resolve) => requests.push({ options, resolve }))
    })

    function Probe({ tenantId, userId, routeOpen }) {
      const { state } = useToABinding(tenantId, routeOpen, userId)
      return state.status === 'ready' ? state.binding.institution_id : state.status
    }

    const render = (tenantId, routeOpen, userId = 'user-a') => act(() => {
      root.render(createElement(Probe, { tenantId, userId, routeOpen }))
    })
    const respond = (index, response) => act(() => requests[index].resolve(response))

    await render('tenant-a', false)
    assert.equal(container.textContent, 'loading')
    await respond(0, Response.json({ institution_id: 'institution-a', row_version: 1 }))

    await render('tenant-a', true)
    assert.equal(container.textContent, 'institution-a')
    assert.equal(requests.length, 2)

    await render('tenant-b', true)
    assert.equal(container.textContent, 'loading')
    assert.equal(requests[1].options.signal.aborted, true)
    assert.equal(requests[2].options.headers.get('X-Tenant-ID'), 'tenant-b')
    await respond(1, Response.json({ institution_id: 'institution-a', row_version: 2 }))
    assert.equal(container.textContent, 'loading')
    await respond(2, Response.json({ institution_id: 'institution-b', row_version: 1 }))

    await render('tenant-b', false)
    assert.equal(container.textContent, 'institution-b')
    await respond(3, Response.json({}, { status: 404 }))
    assert.equal(container.textContent, 'unavailable')

    await render('tenant-b', true)
    await respond(4, Response.json({ institution_id: 'institution-b', row_version: 1 }))
    assert.equal(container.textContent, 'institution-b')
    await render('tenant-b', true, 'user-b')
    assert.equal(container.textContent, 'loading')
    await respond(5, Response.json({}, { status: 403 }))
    assert.equal(container.textContent, 'unavailable')
  } finally {
    await unmount?.()
    dom.window.close()
    await rm(outDir, { recursive: true, force: true })
  }
})
