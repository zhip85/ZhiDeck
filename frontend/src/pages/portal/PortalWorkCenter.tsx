import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { ReadState } from './PortalReadState'
import { usePortalRead } from './usePortalRead'
import { pendingConfirmationsPath, taskPath, tasksPath } from './portalWorkEndpoints'
import type { Confirmation, Task, TaskPage } from './portalWorkEndpoints'
import './mainConversation.css'

export function PortalWorkCenter({ kind }: { kind: 'tasks' | 'confirmations' }) {
  const { t, i18n } = useTranslation('portalApp')
  const [revision, setRevision] = useState(0)
  const refreshWork = () => setRevision((value) => value + 1)
  const tasks = usePortalRead<TaskPage>(kind === 'tasks' ? tasksPath : null, revision)
  const confirmations = usePortalRead<Confirmation[]>(kind === 'confirmations' ? pendingConfirmationsPath : null, revision)
  const [params, setParams] = useSearchParams()
  const taskId = kind === 'tasks' ? params.get('task') : null
  const confirmationId = kind === 'confirmations' ? params.get('confirmation') : null
  const task = usePortalRead<Task>(taskId ? `${taskPath}/${encodeURIComponent(taskId)}` : null, revision)
  const heading = useRef<HTMLHeadingElement>(null)
  const detailHeading = useRef<HTMLHeadingElement>(null)
  const detailTrigger = useRef<HTMLElement>(null)
  const showingDetail = Boolean(taskId || confirmationId)
  useEffect(() => { heading.current?.focus() }, [kind])
  useEffect(() => { if (showingDetail) detailHeading.current?.focus() }, [taskId, confirmationId, showingDetail])

  function closeDetail() {
    setParams({})
    if (detailTrigger.current?.isConnected) detailTrigger.current.focus()
    else heading.current?.focus()
  }

  return (
    <div className="portal-page portal-work-center">
      <header className="page-heading portal-work-heading">
        <h1 ref={heading} tabIndex={-1}>{t(`main.${kind}`)}</h1>
        <button className="secondary-button" onClick={refreshWork} type="button">{t('main.refresh')}</button>
      </header>
      {kind === 'tasks' ? <section className="panel portal-work-section">
        <h2>{t('main.reports')}</h2>
        <ReadState response={tasks} retry={refreshWork}>
          {({ items }) => items.length === 0 ? <p>{t('main.noTasks')}</p> : <ul className="portal-work-list">
            {items.map((item) => <li key={item.id}><button aria-pressed={taskId === item.id} className="text-button"
              onClick={(event) => { detailTrigger.current = event.currentTarget; setParams({ task: item.id }) }}
              type="button">{item.kind} · {t(`main.status.${item.status}`, item.status_label)}</button></li>)}
          </ul>}
        </ReadState>
      </section> : <section className="panel portal-work-section">
        <h2>{t('main.brief')}</h2>
        <ReadState response={confirmations} retry={refreshWork}>
          {(items) => <>
            <p>{t('main.briefConfirmations', { count: items.length })}</p>
            {items.length === 0 ? <p>{t('main.noConfirmations')}</p> : <ul className="portal-work-list">
              {items.map((item) => <li key={item.id}><button aria-pressed={confirmationId === item.id} className="text-button"
                onClick={(event) => { detailTrigger.current = event.currentTarget; setParams({ confirmation: item.id }) }}
                type="button">{item.summary || item.action_kind}</button></li>)}
            </ul>}
          </>}
        </ReadState>
      </section>}

      {showingDetail && <section aria-labelledby="portal-work-detail-title" className="panel portal-work-section portal-work-detail">
        <div className="portal-work-heading">
          <h2 id="portal-work-detail-title" ref={detailHeading} tabIndex={-1}>{t(taskId ? 'main.taskDetails' : 'main.confirmationDetails')}</h2>
          <button className="text-button" onClick={closeDetail} type="button">{t('main.close')}</button>
        </div>
        {taskId ? <ReadState response={task} retry={refreshWork}>
          {(item) => <>
            <p>{item.kind} · {t(`main.status.${item.status}`, item.status_label)}</p>
            <p>{item.id}</p>
            {item.reason && <p>{item.reason}</p>}
            {item.result && <pre>{JSON.stringify(item.result, null, 2)}</pre>}
          </>}
        </ReadState> : <ReadState response={confirmations} retry={refreshWork}>
          {(items) => {
            const item = items.find((entry) => entry.id === confirmationId)
            return item ? <>
              <p>{item.summary || item.action_kind}</p>
              <time dateTime={item.expires_at}>{t('main.expires', { date: new Date(item.expires_at).toLocaleString(i18n.language) })}</time>
              <Link className="text-button portal-work-refresh" to={`/portal/tasks?task=${encodeURIComponent(item.task_id)}`}>{t('main.taskDetails')}</Link>
            </> : <p role="status">{t('main.confirmationUnavailable')}</p>
          }}
        </ReadState>}
      </section>}
    </div>
  )
}
