import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { build } from 'vite'

const outDir = await mkdtemp(join(tmpdir(), 'portal-main-check-'))
try {
  await build({
    logLevel: 'error',
    build: {
      ssr: resolve('tests/check-portal-main.tsx'),
      outDir,
      rollupOptions: { output: { entryFileNames: 'check.mjs' } },
    },
    ssr: { noExternal: true },
  })
  globalThis.document = { documentElement: {} } // i18n initializes the page language at import.
  const { run } = await import(pathToFileURL(join(outDir, 'check.mjs')).href)
  await run()
} finally {
  await rm(outDir, { recursive: true, force: true })
}
