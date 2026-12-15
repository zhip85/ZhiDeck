import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import i18next from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { matchRoutes, MemoryRouter, Navigate } from 'react-router-dom'
import { PortalCapabilityCardList } from '../src/pages/portal/PortalCapabilityCards'
import type { CapabilityCard } from '../src/pages/portal/PortalCapabilityCards'
import { portalRouteObjects } from '../src/portal/portalRoutes'
import portalApp from '../src/i18n/zh-CN/portalApp.json'

export async function run() {
  const enabled = portalRouteObjects({ nav_projects: true, nav_app_library: true }, () => {}, <main />, <section />)
  const disabled = portalRouteObjects({ nav_projects: false, nav_app_library: false }, () => {}, <main />, <section />)
  for (const url of ['/portal/search', '/portal/login', '/portal/retired']) {
    const match = matchRoutes(enabled, url)?.at(-1)
    assert.equal(match?.route.element.type, Navigate, url)
    assert.equal(match?.route.element.props.to, '/portal', url)
    assert.equal(match?.route.element.props.replace, true, url)
  }
  for (const [url, route, id] of [
    ['/portal', '/portal'],
    ['/portal?app=app-id', '/portal'],
    ['/portal/c/legacy-id', '/portal/c/:conversationId', { conversationId: 'legacy-id' }],
    ['/portal/projects', '/portal/projects'],
    ['/portal/projects/project-id', '/portal/projects/:projectId', { projectId: 'project-id' }],
    ['/portal/apps', '/portal/apps'],
    ['/portal/profile', '/portal/profile'],
    ['/portal/dispatch', '/portal/dispatch'],
    ['/portal/tasks?task=task-id', '/portal/tasks'],
    ['/portal/confirmations?confirmation=confirmation-id', '/portal/confirmations'],
  ] as const) {
    const match = matchRoutes(enabled, url)?.at(-1)
    assert.equal(match?.route.path, route, url)
    assert.notEqual(match?.route.element.type, Navigate, url)
    if (id) assert.deepEqual(match?.params, id)
  }
  for (const url of ['/portal/projects', '/portal/projects/project-id', '/portal/apps', '/portal/search']) {
    assert.equal(matchRoutes(disabled, url)?.at(-1)?.route.element.type, Navigate, url)
  }

  const fixture = JSON.parse(readFileSync('../backend/tests/fixtures/FX-WP-CARD-1.json', 'utf8')) as {
    candidates: { card: CapabilityCard }[]
    expected_order: string[]
  }
  const cards = fixture.expected_order.map((id) => fixture.candidates.find(({ card }) => card.id === id)!.card)
  const i18n = i18next.createInstance()
  await i18n.init({ lng: 'zh-CN', resources: { 'zh-CN': { portalApp } } })
  const render = (items: CapabilityCard[]) => renderToStaticMarkup(
    <I18nextProvider i18n={i18n}>
      <MemoryRouter>
        <PortalCapabilityCardList cards={items} onDispatch={() => {}} />
      </MemoryRouter>
    </I18nextProvider>,
  )
  const markup = render(cards)
  assert.deepEqual([...markup.matchAll(/data-card-id="([^"]+)"/g)].map((match) => match[1]), ['C2', 'C1'])
  assert.match(markup, /data-card-id="C2"[^]*?需派本地[^]*?data-card-id="C1"[^]*?云端可跑/)
  assert.match(markup, /href="\/portal\?app=00000000-0000-4000-8000-000000000001"/)
  assert.deepEqual([...render([...cards].reverse()).matchAll(/data-card-id="([^"]+)"/g)].map((match) => match[1]), ['C1', 'C2'])
  console.log('Portal route matrix and FX-WP-CARD-1 markup passed')
}
