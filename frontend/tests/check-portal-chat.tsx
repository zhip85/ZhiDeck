import assert from 'node:assert/strict'
import { afterEach, test } from 'node:test'
import { act, StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { createMemoryRouter, RouterProvider, useParams } from 'react-router-dom'
import i18n from '../src/i18n'
import PortalMainConversation from '../src/pages/portal/PortalMainConversation'
import { PortalProvider } from '../src/portal/portalContext'
import type { PortalConfig } from '../src/portal/portalTypes'

const config: PortalConfig = {
  portal_name: 'BeeWork', input_placeholder: '', answer_style: 'balanced',
  nav_search: true, nav_projects: true, nav_app_library: true, nav_recent: true, nav_pinned: true,
  file_upload: false, voice_input: false, profile_edit: false, personal_memory: false,
  task_notifications: false, delisted_history: 'readonly', has_default_agent: true, has_console: false,
  default_agent_mode: 'legacy_assistant',
}
const original = '  原始问题\n请保留这行  '
const sessionId = 'session-1'
const conversationPath = `/portal/c/${sessionId}`
const runId = 'run-1'
const confirmation = { run_id: runId, seq: 3, confirmation_seq: 0, tool: 'update' }
const originalFetch = globalThis.fetch
let root: ReturnType<typeof createRoot> | undefined

export function ConversationRoute() {
  const { conversationId } = useParams()
  return <PortalMainConversation conversationId={conversationId} key={conversationId} />
}

afterEach(async () => {
  if (root) await act(() => root?.unmount())
  globalThis.fetch = originalFetch
  document.body.replaceChildren()
})

async function open(path = '/portal', initialConfirmation?: 'pending' | 'confirmed') {
  const requests: Record<string, unknown>[] = []
  const approvals: Record<string, unknown>[] = []
  const resumes: string[] = []
  const history = [{ id: 'previous', role: 'assistant', content: '已有历史' }]
  let pending = initialConfirmation && { ...confirmation, status: initialConfirmation, user_message_id: 'original-user' }
  if (initialConfirmation) {
    history.push(
      { id: 'original-user', role: 'user', content: original.trim() },
      { id: 'other-user', role: 'user', content: '另一轮的输入' },
    )
  }
  let stream: ReadableStreamDefaultController<Uint8Array>
  let resumed: ReadableStreamDefaultController<Uint8Array>
  globalThis.fetch = async (url, options) => {
    if (url === '/api/v1/portal/me/chat') {
      requests.push(JSON.parse(String(options?.body)))
      return new Response(new ReadableStream<Uint8Array>({ start(controller) { stream = controller } }))
    }
    if (url === `/api/v1/portal/me/conversations/${sessionId}/messages`) {
      return Response.json({ conversation: { id: sessionId, title: '会话' }, messages: history, pending_confirmation: pending })
    }
    if (url === `/api/v1/portal/me/chat/${runId}/confirm`) {
      assert.equal(options?.method, 'POST')
      approvals.push(JSON.parse(String(options?.body)))
      return Response.json({ status: 'queued' })
    }
    if (typeof url === 'string' && url.startsWith(`/api/v1/portal/me/chat/${runId}/events?`)) {
      resumes.push(url)
      return new Response(new ReadableStream<Uint8Array>({ start(controller) { resumed = controller } }))
    }
    if (url === '/api/v1/portal/me/capability-cards' || url === '/api/v1/cross-end/confirmations') {
      return Response.json({ items: [] })
    }
    throw new Error(`Unexpected request ${url}`)
  }

  const router = createMemoryRouter([
    { path: '/portal', element: <PortalMainConversation /> },
    { path: '/portal/c/:conversationId', element: <ConversationRoute /> },
  ], { initialEntries: [path] })
  const host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => {
    root?.render(
      <StrictMode>
        <PortalProvider value={{
          tenantId: 'tenant', config, userName: 'Tester', apps: [], resources: [],
          conversations: [], projects: [], defaultAppId: null, reload: () => {},
        }} onSeatLost={() => {}}>
          <RouterProvider router={router} />
        </PortalProvider>
      </StrictMode>,
    )
  })

  return {
    requests, approvals, resumes, history, router,
    async event(name: string, data: Record<string, unknown>) {
      await act(async () => {
        if (name === 'confirmation_required') {
          pending = { ...confirmation, status: 'pending', user_message_id: 'original-user' }
        }
        emit(stream, name, data)
        if (name === 'done' || name === 'confirmation_required') stream.close()
      })
    },
    async resumeEvent(name: string, data: Record<string, unknown>) {
      await act(async () => {
        emit(resumed, name, data)
        if (['error', 'done', 'cancelled', 'confirmation_required'].includes(name)) resumed.close()
      })
    },
    async disconnect() {
      await act(async () => stream.error(new Error('Connection lost')))
    },
  }
}

function emit(stream: ReadableStreamDefaultController<Uint8Array>, name: string, data: Record<string, unknown>) {
  stream.enqueue(new TextEncoder().encode(`event: ${name}\ndata: ${JSON.stringify(data)}\n\n`))
}

function input() {
  const field = document.querySelector('textarea')
  assert.ok(field)
  return field
}

async function edit(text: string) {
  await act(async () => {
    const field = input()
    const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value')?.set
    setter?.call(field, text)
    field.dispatchEvent(new window.Event('input', { bubbles: true }))
  })
}

function button(label: string) {
  const match = [...document.querySelectorAll('button')].find((item) => item.textContent?.trim() === label)
  assert.ok(match, label)
  return match
}

async function submit() {
  const send = document.querySelector<HTMLButtonElement>('.portal-send')
  assert.ok(send)
  assert.equal(send.disabled, false)
  await act(async () => send.click())
}

await i18n.changeLanguage('zh-CN')
await test('provider error restores the first draft across navigation and permits a single edited send', async () => {
  const { requests, history, router, event } = await open()
  await edit(original)
  await submit()
  await event('start', { conversation_id: sessionId })
  history.push({ id: 'original-user', role: 'user', content: original.trim() })
  await event('error', { code: 'provider_error', message: '模型运行失败' })

  assert.equal(router.state.location.pathname, conversationPath)
  assert.deepEqual(router.state.location.state, { portalSendError: '模型运行失败' })
  assert.equal(input().value, original)
  assert.equal(input().disabled, false)
  assert.match(document.querySelector('[role="alert"]')?.textContent ?? '', /模型运行失败/)
  assert.deepEqual([...document.querySelectorAll('.portal-msg.user p')].map((item) => item.textContent), [original.trim()])
  assert.equal(requests.length, 1)
  assert.equal(requests[0].message, original.trim())

  await edit('改过的问题')
  await submit()
  assert.equal(requests.length, 2)
  assert.equal(requests[1].conversation_id, sessionId)
  assert.equal(requests[1].message, '改过的问题')
  assert.notEqual(requests[1].client_message_id, requests[0].client_message_id)
  await event('start', { conversation_id: sessionId })
  await event('done', { message: { content: '回答' } })
  assert.equal(input().value, '')
  assert.equal(document.querySelector('[role="alert"]'), null)
})

await test('relay timeout restores the original input in an existing conversation without replay', async () => {
  const { requests, event } = await open(conversationPath)
  await edit(original)
  await submit()
  await event('start', { conversation_id: sessionId })
  await event('error', { code: 'timeout', message: '智能体响应超时' })

  assert.equal(input().value, original)
  assert.match(document.querySelector('[role="alert"]')?.textContent ?? '', /智能体响应超时/)
  assert.match(document.querySelector('.portal-messages')?.textContent ?? '', /已有历史/)
  assert.equal(requests.length, 1)
})

await test('terminal recovery keeps typing that occurred while the request was running', async () => {
  const { requests, event } = await open()
  await edit(original)
  await submit()
  await event('start', { conversation_id: sessionId })
  await edit('下一条草稿')
  await event('error', { code: 'timeout', message: '智能体响应超时' })

  assert.equal(input().value, '下一条草稿')
  await act(async () => button('将原输入加入草稿').click())
  assert.equal(input().value, `${original}\n\n下一条草稿`)
  assert.equal(document.activeElement, input())
  assert.equal(requests.length, 1)
})

await test('transport interruption before a terminal frame can still replay with the same key', async () => {
  const { requests, event, disconnect } = await open(conversationPath)
  await edit(original)
  await submit()
  await event('start', { conversation_id: sessionId })
  await disconnect()

  assert.equal(input().disabled, true)
  assert.equal(requests.length, 1)
  await act(async () => button('重试').click())
  assert.equal(requests.length, 2)
  assert.deepEqual(requests[1], requests[0])
  await event('start', { conversation_id: sessionId })
  await event('error', { code: 'provider_error', message: '模型运行失败' })
  assert.equal(input().value, original)
  assert.equal(input().disabled, false)
  assert.equal(requests.length, 2)
})

await test('provider error after approving the first turn restores the original draft after navigation', async () => {
  const { requests, approvals, resumes, history, router, event, resumeEvent } = await open()
  await edit(original)
  await submit()
  await event('start', { conversation_id: sessionId, run_id: runId })
  history.push({ id: 'original-user', role: 'user', content: original.trim() })
  await event('confirmation_required', confirmation)
  assert.equal(router.state.location.pathname, conversationPath)

  await act(async () => button('确认执行').click())
  assert.deepEqual(approvals, [{ approved: true, confirmation_seq: 0 }])
  assert.deepEqual(resumes, [`/api/v1/portal/me/chat/${runId}/events?after_seq=3`])
  await resumeEvent('confirmation_accepted', { run_id: runId, seq: 4 })
  await resumeEvent('error', { code: 'provider_error', message: '模型运行失败' })

  assert.equal(input().value, original)
  assert.match(document.querySelector('[role="alert"]')?.textContent ?? '', /模型运行失败/)
  assert.equal(document.querySelector('.portal-confirmation'), null)
  assert.equal(requests.length, 1)
  await edit('改过的问题')
  await submit()
  assert.equal(requests.length, 2)
  assert.equal(requests[1].conversation_id, sessionId)
  assert.equal(requests[1].message, '改过的问题')
  assert.notEqual(requests[1].client_message_id, requests[0].client_message_id)
  await event('start', { conversation_id: sessionId })
  await event('done', { message: { content: '回答' } })
})

await test('resumed relay timeout preserves newer typing and offers to restore the confirmed turn', async () => {
  const { requests, event, resumeEvent } = await open(conversationPath)
  await edit(original)
  await submit()
  await event('start', { conversation_id: sessionId, run_id: runId })
  await event('confirmation_required', confirmation)
  await act(async () => button('确认执行').click())
  await edit('下一条草稿')
  await resumeEvent('error', { code: 'timeout', message: '智能体响应超时' })

  assert.equal(input().value, '下一条草稿')
  assert.match(document.querySelector('[role="alert"]')?.textContent ?? '', /智能体响应超时/)
  await act(async () => button('将原输入加入草稿').click())
  assert.equal(input().value, `${original}\n\n下一条草稿`)
  assert.equal(document.activeElement, input())
  assert.equal(requests.length, 1)
})

for (const status of ['pending', 'confirmed'] as const) {
  await test(`a resumed ${status} run restores its own saved user message after reopening the conversation`, async () => {
    const { approvals, requests, resumeEvent } = await open(conversationPath, status)
    if (status === 'pending') await act(async () => button('确认执行').click())
    await resumeEvent('error', { code: 'provider_error', message: '模型运行失败' })

    assert.equal(input().value, original.trim())
    assert.equal(approvals.length, status === 'pending' ? 1 : 0)
    assert.equal(requests.length, 0)
  })
}

await test('successful approval and terminal cancellation leave the composer draft intact', async () => {
  const { requests, resumes, event, resumeEvent } = await open(conversationPath)
  for (const [name, data] of [
    ['done', { message: { content: '回答' } }],
    ['error', { code: 'cancelled', message: '操作已取消' }],
  ] as const) {
    await edit(original)
    await submit()
    await event('start', { conversation_id: sessionId, run_id: runId })
    await event('confirmation_required', confirmation)
    await act(async () => button('确认执行').click())
    await edit('下一条草稿')
    await resumeEvent(name, data)
    assert.equal(input().value, '下一条草稿')
    assert.equal(document.querySelector('.portal-confirmation'), null)
    assert.equal([...document.querySelectorAll('button')].some((item) => item.textContent?.trim() === '将原输入加入草稿'), false)
  }
  assert.equal(resumes.length, 2)
  assert.equal(requests.length, 2)
})
