import { renderToStaticMarkup } from 'react-dom/server'
import { ComponentRenderer } from './ComponentRenderer'
import { safeUrl } from './renderer-utils'

const PAYLOAD = '<img src=x onerror="alert(1)"><script>alert(2)</script>'

/** Entry for ``npm run test:renderer``: renders hostile payloads and reports the markup. */
export function run() {
  const card = renderToStaticMarkup(<ComponentRenderer kind="card" data={{ name: PAYLOAD, subtitle: PAYLOAD, price: PAYLOAD, tags: [PAYLOAD], rating: PAYLOAD, stock: PAYLOAD, action: { label: PAYLOAD, url: 'javascript:alert(3)' } }} />)
  const comparison = renderToStaticMarkup(<ComponentRenderer kind="comparison" data={{ title: PAYLOAD, features: [PAYLOAD], products: [{ name: PAYLOAD, values: [PAYLOAD], recommended: true }], summary: PAYLOAD, footnote: PAYLOAD }} />)
  const timeline = renderToStaticMarkup(<ComponentRenderer kind="timeline" data={{ orderNo: PAYLOAD, status: PAYLOAD, carrier: PAYLOAD, trackingNo: PAYLOAD, eta: PAYLOAD, steps: [{ label: PAYLOAD, time: PAYLOAD, location: PAYLOAD, done: false }] }} />)
  const form = renderToStaticMarkup(<ComponentRenderer kind="form" data={{ title: PAYLOAD, service: PAYLOAD, confirmLabel: PAYLOAD, dates: [{ date: PAYLOAD, weekday: PAYLOAD, available: true }], slots: [{ time: PAYLOAD, available: false }] }} />)
  const proposal = renderToStaticMarkup(<ComponentRenderer kind="proposal" locale="zh-CN" data={{ title: PAYLOAD, subtitle: PAYLOAD, members: [{ name: PAYLOAD, role: PAYLOAD, age: PAYLOAD, items: [{ kind: PAYLOAD, product: PAYLOAD, coverage: PAYLOAD, premium: PAYLOAD }], subtotal: PAYLOAD }], total: PAYLOAD, summary: PAYLOAD, footnote: PAYLOAD, action: { label: PAYLOAD, url: 'javascript:alert(4)' } }} />)
  const proposalEn = renderToStaticMarkup(<ComponentRenderer kind="proposal" locale="en" data={{ title: 'Plan', members: [], total: '$100' }} />)
  const proposalZh = renderToStaticMarkup(<ComponentRenderer kind="proposal" locale="zh-CN" data={{ title: '计划书', members: [], total: '¥100' }} />)
  const generic = renderToStaticMarkup(<ComponentRenderer kind="other" data={{ title: PAYLOAD }} />)
  const broken = renderToStaticMarkup(<ComponentRenderer kind="card" data="not an object" />)
  return {
    markup: { card, comparison, timeline, form, proposal, generic, broken },
    proposalLocales: { en: proposalEn, zh: proposalZh },
    urls: [safeUrl('javascript:alert(1)'), safeUrl('data:text/html,x'), safeUrl('https://ok.example.com/a?b=1'), safeUrl('http://ok.example.com'), safeUrl(42), safeUrl('not a url')],
  }
}
