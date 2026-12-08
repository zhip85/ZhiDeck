import { mkdtemp, rm } from 'node:fs/promises'
import { join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { JSDOM } from 'jsdom'
import { build } from 'vite'

process.env.NODE_ENV = 'development' // React exposes act only in development.

const outDir = await mkdtemp(resolve('node_modules/.portal-chat-check-'))
const dom = new JSDOM('<!doctype html><html lang="zh-CN"><body></body></html>', { url: 'http://localhost/portal' })
try {
  await build({
    logLevel: 'error',
    build: {
      ssr: resolve('tests/check-portal-chat.tsx'),
      outDir,
      rollupOptions: { output: { entryFileNames: 'check.mjs' } },
    },
  })
  globalThis.window = dom.window
  globalThis.document = dom.window.document
  globalThis.HTMLElement = dom.window.HTMLElement
  globalThis.IS_REACT_ACT_ENVIRONMENT = true
  dom.window.HTMLElement.prototype.scrollIntoView = () => {}
  await import(pathToFileURL(join(outDir, 'check.mjs')).href)
} finally {
  dom.window.close()
  await rm(outDir, { recursive: true, force: true })
}
