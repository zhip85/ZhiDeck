import { useEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocation } from 'react-router-dom'
import PortalChat from '../../portal/PortalChat'
import { PortalCapabilityCardList } from './PortalCapabilityCards'
import type { CapabilityCard } from './PortalCapabilityCards'
import { usePortal } from '../../portal/portalContext'
import './mainConversation.css'

const taskPath = '/api/v1/device-tasks'
const crossEndPath = '/api/v1/cross-end'
type Page<T> = { items: T[]; total: number }
type Task = { id: string; device_id: string; kind: string; status: string; status_label: string; result: Record<string, unknown> | null; reason: string | null }
type Device = { id: string; name: string; online: boolean }
type Confirmation = { id: string; task_id: string; action_kind: string; summary: string; expires_at: string }
const tools = ['dispatch', 'sideChat', 'tasks', 'confirmations'] as const
type Panel = Exclude<typeof tools[number], 'sideChat'>
type Detail = { kind: 'task'; id: string } | { kind: 'confirmation'; id: string }
type DispatchAttempt = { body: string; key: string; pending: boolean }

function usePortalRead<T>(path: string | null, revision: number) {
  const { request } = usePortal()
  const [response, setResponse] = useState<{ path: string; revision: number; data?: T; error?: string }>()
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    request<T>(path, { signal: controller.signal })
      .then((data) => { if (!controller.signal.aborted) setResponse({ path, revision, data }) })
      .catch((error: Error) => { if (!controller.signal.aborted) setResponse({ path, revision, error: error.message }) })
    return () => controller.abort()
  }, [path, request, revision])
  return response?.path === path && response.revision === revision ? response : undefined
}

function ReadState<T>({ response, retry, children }: {
  response?: { data?: T; error?: string }
  retry: () => void
  children: (data: T) => ReactNode
}) {
  const { t } = useTranslation('portalApp')
  if (response?.error) return <div role="alert"><p>{response.error}</p><button className="text-button" onClick={retry} type="button">{t('retry')}</button></div>
  if (response?.data === undefined) return <p role="status">{t('loading')}</p>
  return children(response.data)
}

function DispatchForm({ onDispatch, sending }: { onDispatch: (device: string, path: string) => Promise<void>; sending: boolean }) {
  const { t } = useTranslation('portalApp')
  const [revision, setRevision] = useState(0)
  const devices = usePortalRead<{ items: Device[] }>(taskPath + '/devices', revision)
  const [device, setDevice] = useState('')
  const [path, setPath] = useState('')
  const [error, setError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (sending || !device || !path.trim()) return
    setError('')
    try {
      await onDispatch(device, path.trim())
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : t('main.dispatchFailed'))
    }
  }

  return (
    <ReadState response={devices} retry={() => setRevision((value) => value + 1)}>
      {({ items }) => items.length === 0 ? <p>{t('main.noDevices')}</p> : (
        <form className="portal-work-form" onSubmit={(event) => void submit(event)}>
          <p>{t('main.dispatchHint')}</p>
          <label>{t('main.device')}
            <select disabled={sending} onChange={(event) => setDevice(event.target.value)} required value={device}>
              <option value="">{t('main.chooseDevice')}</option>
              {items.map((item) => <option key={item.id} value={item.id}>{item.name} · {t(item.online ? 'main.online' : 'main.offline')}</option>)}
            </select>
          </label>
          <label>{t('main.filePath')}<input disabled={sending} onChange={(event) => setPath(event.target.value)} required value={path} /></label>
          {error && <p className="portal-error" role="alert">{error}</p>}
          <button className="primary-button" disabled={sending || !device || !path.trim()} type="submit">{t(sending ? 'main.dispatching' : 'main.dispatch')}</button>
        </form>
      )}
    </ReadState>
  )
}

export default function PortalMainConversation({ conversationId }: { conversationId?: string }) {
  const { t, i18n } = useTranslation('portalApp')
  const { state } = useLocation()
  const initialError = conversationId && typeof state?.portalSendError === 'string' ? state.portalSendError : undefined
  const { reload, request } = usePortal()
  const [sideChat, setSideChat] = useState<{ id?: string; error?: string } | null>(null)
  const [mainBusy, setMainBusy] = useState(false)
  const [sideBusy, setSideBusy] = useState(false)
  const [panel, setPanel] = useState<Panel | null>(null)
  const [detail, setDetail] = useState<Detail | null>(null)
  const panelHeading = useRef<HTMLHeadingElement>(null)
  const detailHeading = useRef<HTMLHeadingElement>(null)
  const sideHeading = useRef<HTMLDivElement>(null)
  const detailTrigger = useRef<HTMLElement | null>(null)
  const sideOpen = sideChat !== null
  useEffect(() => { if (panel) panelHeading.current?.focus() }, [panel])
  useEffect(() => { if (detail) detailHeading.current?.focus() }, [detail])
  useEffect(() => { if (sideOpen) sideHeading.current?.focus() }, [sideOpen])
  const lastSubmission = useRef<DispatchAttempt | null>(null)
  const [dispatching, setDispatching] = useState(false)
  const [revision, setRevision] = useState(0)
  const refresh = () => setRevision((value) => value + 1)
  const cards = usePortalRead<{ items: CapabilityCard[] }>(conversationId ? null : '/api/v1/portal/me/capability-cards', revision)
  const tasks = usePortalRead<Page<Task>>(taskPath + '?limit=10', revision)
  const confirmations = usePortalRead<Confirmation[]>(crossEndPath + '/confirmations?status=pending', revision)
  const task = usePortalRead<Task>(detail?.kind === 'task' ? `${taskPath}/${detail.id}` : null, revision)
  const confirmation = confirmations?.data?.find((entry) => detail?.kind === 'confirmation' && entry.id === detail.id)

  function toggleSideChat() {
    if (sideOpen) {
      if (sideChat.id) reload()
      setSideChat(null)
      document.getElementById('portal-work-action-sideChat')?.focus()
    } else {
      setPanel(null)
      setDetail(null)
      setSideChat({})
    }
  }

  function openDetail(next: Detail, trigger: HTMLElement | null) {
    detailTrigger.current = trigger
    setDetail(next)
  }

  function closeDetail() {
    setDetail(null)
    const trigger = detailTrigger.current
    if (trigger?.isConnected && !trigger.closest('[hidden]')) trigger.focus()
    else if (panelHeading.current) panelHeading.current.focus()
    else document.getElementById(`portal-work-action-${detail?.kind === 'confirmation' ? 'confirmations' : 'tasks'}`)?.focus()
  }

  function closePanel() {
    document.getElementById(`portal-work-action-${panel}`)?.focus()
    setPanel(null)
  }

  async function dispatch(device: string, path: string) {
    if (lastSubmission.current?.pending) return
    const payload = { device_id: device, action: { kind: 'file.read', params: { path } }, confirm_level: 'L0', source: 'portal' }
    const body = JSON.stringify(payload)
    const key = lastSubmission.current?.body === body ? lastSubmission.current.key : crypto.randomUUID()
    lastSubmission.current = { body, key, pending: true }
    setDispatching(true)
    try {
      const task = await request<Task>(taskPath, { method: 'POST', body: JSON.stringify({ ...payload, idempotency_key: key }) })
      lastSubmission.current = null
      openDetail({ kind: 'task', id: task.id }, document.getElementById('portal-work-action-dispatch'))
      setPanel(null)
      refresh()
    } finally {
      if (lastSubmission.current) lastSubmission.current.pending = false
      setDispatching(false)
    }
  }

  return (
    <div className="portal-workspace">
      <header className="portal-work-toolbar">
        <div aria-label={t('main.tools')} className="portal-work-actions" role="group">
          {tools.map((name) => {
            const expanded = name === 'sideChat' ? sideOpen : panel === name
            return <button
              aria-controls={expanded ? (name === 'sideChat' ? 'portal-side-chat' : 'portal-work-tool') : undefined}
              aria-expanded={expanded}
              className="secondary-button"
              disabled={dispatching || (name === 'sideChat' && (mainBusy || sideBusy))}
              id={`portal-work-action-${name}`}
              key={name}
              onClick={() => {
                if (name === 'sideChat') toggleSideChat()
                else if (expanded) closePanel()
                else setPanel(name)
              }}
              type="button"
            >{t(name === 'sideChat' && sideOpen ? 'main.closeSideChat' : `main.${name}`)}</button>
          })}
        </div>

        {panel && <section aria-labelledby="portal-work-tool-title" className="panel portal-work-section" id="portal-work-tool">
          <div className="portal-work-heading">
            <h2 id="portal-work-tool-title" ref={panelHeading} tabIndex={-1}>{t(`main.${panel}`)}</h2>
            <button className="text-button" disabled={dispatching} onClick={closePanel} type="button">{t('main.close')}</button>
          </div>
          {panel === 'dispatch' && <DispatchForm onDispatch={dispatch} sending={dispatching} />}
          {panel === 'tasks' && <>
            <button className="text-button portal-work-refresh" onClick={refresh} type="button">{t('main.refresh')}</button>
            <ReadState response={tasks} retry={refresh}>
              {({ items }) => items.length === 0 ? <p>{t('main.noTasks')}</p> : <ul className="portal-work-list">
                {items.map((item) => <li key={item.id}><button aria-pressed={detail?.kind === 'task' && detail.id === item.id} className="text-button" onClick={(event) => openDetail({ kind: 'task', id: item.id }, event.currentTarget)} type="button">{item.kind} · {t(`main.status.${item.status}`, item.status_label)}</button></li>)}
              </ul>}
            </ReadState>
          </>}
          {panel === 'confirmations' && <>
            <button className="text-button portal-work-refresh" onClick={refresh} type="button">{t('main.refresh')}</button>
            <ReadState response={confirmations} retry={refresh}>
              {(items) => items.length === 0 ? <p>{t('main.noConfirmations')}</p> : <ul className="portal-work-list">
                {items.map((item) => <li key={item.id}>
                  <button aria-pressed={detail?.kind === 'confirmation' && detail.id === item.id} className="text-button" onClick={(event) => openDetail({ kind: 'confirmation', id: item.id }, event.currentTarget)} type="button">{item.summary || item.action_kind}</button>
                </li>)}
              </ul>}
            </ReadState>
          </>}
        </section>}
      </header>

      <div className="portal-work-main" hidden={sideOpen}>
        <PortalChat conversationId={conversationId} initialError={initialError} mainConversation onBusyChange={setMainBusy}>
          <section className="panel portal-work-section" aria-labelledby="portal-brief-title">
            <div className="portal-work-heading">
              <h2 id="portal-brief-title">{t('main.brief')}</h2>
              <button className="text-button" onClick={refresh} type="button">{t('main.refresh')}</button>
            </div>
            <ReadState response={confirmations} retry={refresh}>
              {(entries) => <p>{t('main.briefConfirmations', { count: entries.length })}</p>}
            </ReadState>
          </section>
          <section className="panel portal-work-section" aria-labelledby="portal-reports-title">
            <h2 id="portal-reports-title">{t('main.reports')}</h2>
            <ReadState response={tasks} retry={refresh}>
              {({ items }) => items.length === 0 ? <p>{t('main.noTasks')}</p> : (
                <ul className="portal-work-list">
                  {items.slice(0, 3).map((item) => <li key={item.id}><button className="text-button" onClick={(event) => openDetail({ kind: 'task', id: item.id }, event.currentTarget)} type="button">{item.kind} · {t(`main.status.${item.status}`, item.status_label)}</button></li>)}
                </ul>
              )}
            </ReadState>
          </section>
          <section className="panel portal-work-section" aria-labelledby="portal-capability-title">
            <h2 id="portal-capability-title">{t('main.capabilities')}</h2>
            <ReadState response={cards} retry={refresh}>
              {({ items }) => <PortalCapabilityCardList cards={items} onDispatch={() => setPanel('dispatch')} />}
            </ReadState>
          </section>
        </PortalChat>
      </div>
      {sideChat && <div className="portal-work-main" id="portal-side-chat" ref={sideHeading} tabIndex={-1}>
        <PortalChat
          conversationId={sideChat.id}
          initialError={sideChat.error}
          key={sideChat.id ?? 'side-new'}
          mainConversation
          onBusyChange={setSideBusy}
          onConversationStarted={(id, error) => setSideChat({ id, error })}
        />
      </div>}

      {detail && <aside aria-labelledby="portal-work-detail-title" className="panel portal-work-section portal-work-detail">
        <div className="portal-work-heading">
          <h2 id="portal-work-detail-title" ref={detailHeading} tabIndex={-1}>{t(detail.kind === 'task' ? 'main.taskDetails' : 'main.confirmationDetails')}</h2>
          <button className="text-button" onClick={closeDetail} type="button">{t('main.close')}</button>
        </div>
        {detail.kind === 'task' ? <ReadState response={task} retry={refresh}>
          {(item) => <>
            <p>{item.kind} · {t(`main.status.${item.status}`, item.status_label)}</p>
            <p>{item.id}</p>
            {item.reason && <p>{item.reason}</p>}
            {item.result && <pre>{JSON.stringify(item.result, null, 2)}</pre>}
          </>}
        </ReadState> : <ReadState response={confirmations} retry={refresh}>
          {() => confirmation ? <>
            <p>{confirmation.summary || confirmation.action_kind}</p>
            <time dateTime={confirmation.expires_at}>{t('main.expires', { date: new Date(confirmation.expires_at).toLocaleString(i18n.language) })}</time>
            <button className="text-button portal-work-refresh" onClick={() => setDetail({ kind: 'task', id: confirmation.task_id })} type="button">{t('main.taskDetails')}</button>
          </> : <p role="status">{t('main.confirmationUnavailable')}</p>}
        </ReadState>}
      </aside>}
    </div>
  )
}
