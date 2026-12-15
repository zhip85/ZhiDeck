import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { usePortal } from '../../portal/portalContext'
import { ReadState } from './PortalReadState'
import { usePortalRead } from './usePortalRead'
import { taskPath } from './portalWorkEndpoints'
import './mainConversation.css'

type Device = { id: string; name: string; online: boolean }
type DispatchAttempt = { body: string; key: string; pending: boolean }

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

export function PortalDispatch() {
  const { t } = useTranslation('portalApp')
  const { request } = usePortal()
  const navigate = useNavigate()
  const lastSubmission = useRef<DispatchAttempt | null>(null)
  const [dispatching, setDispatching] = useState(false)
  const heading = useRef<HTMLHeadingElement>(null)
  const dispatchRequest = useRef<AbortController | null>(null)
  useEffect(() => {
    heading.current?.focus()
    return () => dispatchRequest.current?.abort()
  }, [])

  async function dispatch(device: string, path: string) {
    if (lastSubmission.current?.pending) return
    const payload = { device_id: device, action: { kind: 'file.read', params: { path } }, confirm_level: 'L0', source: 'portal' }
    const body = JSON.stringify(payload)
    const key = lastSubmission.current?.body === body ? lastSubmission.current.key : crypto.randomUUID()
    lastSubmission.current = { body, key, pending: true }
    const controller = new AbortController()
    dispatchRequest.current = controller
    setDispatching(true)
    try {
      const task = await request<{ id: string }>(taskPath, { method: 'POST', body: JSON.stringify({ ...payload, idempotency_key: key }), signal: controller.signal })
      if (controller.signal.aborted) return
      lastSubmission.current = null
      navigate(`/portal/tasks?task=${task.id}`)
    } catch (failure) {
      if (!controller.signal.aborted) throw failure
    } finally {
      dispatchRequest.current = null
      if (lastSubmission.current) lastSubmission.current.pending = false
      if (!controller.signal.aborted) setDispatching(false)
    }
  }


  return (
    <div className="portal-page">
      <header className="page-heading"><h1 ref={heading} tabIndex={-1}>{t('main.dispatch')}</h1></header>
      <section className="panel portal-work-section"><DispatchForm onDispatch={dispatch} sending={dispatching} /></section>
    </div>
  )
}
