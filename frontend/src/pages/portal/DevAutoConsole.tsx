import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { usePortal } from '../../portal/portalContext'
import { ReadState } from './PortalReadState'
import { usePortalRead } from './usePortalRead'
import './devauto.css'

type Lane = 'primary' | 'secondary'
type TaskStatus = 'queued' | 'running' | 'done'

type Overview = {
  observed_at: string
  queues: ({ lane: Lane } & Record<TaskStatus, number>)[]
  tasks: { reference: string; lane: Lane; status: TaskStatus; updated_at: string }[]
  confirmations: { id: string; status: 'pending' | 'approved' | 'rejected' | 'executed' | 'executed_blocked' }[] | null
  confirmation_pending: number | null
  stale_running: number
}

const queueStates: TaskStatus[] = ['queued', 'running', 'done']

export function DevAutoConsole() {
  const { t, i18n } = useTranslation('portalApp')
  const { config } = usePortal()
  const [revision, setRevision] = useState(0)
  const heading = useRef<HTMLHeadingElement>(null)
  const result = usePortalRead<Overview>('/api/v1/portal/me/devauto', revision)
  const errorKey = result?.status === 403 ? 'denied' : result?.status === 404 ? 'unmounted' : 'unavailable'
  const response = result?.error ? { ...result, error: t(`devauto.errors.${errorKey}`) } : result
  const refresh = () => setRevision((current) => current + 1)
  const date = new Intl.DateTimeFormat(i18n.language, { dateStyle: 'medium', timeStyle: 'short' })
  const number = new Intl.NumberFormat(i18n.language)

  useEffect(() => { heading.current?.focus() }, [])

  return (
    <div className="portal-page portal-work-center portal-devauto">
      <Link className="text-button" to={config.nav_app_library ? '/portal/apps' : '/portal'}>{t('devauto.back')}</Link>
      <header className="page-heading portal-work-heading">
        <div>
          <h1 ref={heading} tabIndex={-1}>DevAuto</h1>
          <p>{t('devauto.description')}</p>
        </div>
        {response?.data && <button className="secondary-button" type="button" onClick={refresh}>{t('main.refresh')}</button>}
      </header>
      <ReadState response={response} retry={refresh}>
        {(data) => <>
          <section className="panel portal-work-section" aria-labelledby="devauto-queues">
            <h2 id="devauto-queues">{t('devauto.queues')}</h2>
            <div className="devauto-columns">
              {data.queues.map((queue) => <div key={queue.lane} className="devauto-lane">
                <h3>{t(`devauto.lane.${queue.lane}`)}</h3>
                <dl>
                  {queueStates.map((state) => <div key={state}>
                    <dt>{t(`devauto.state.${state}`)}</dt>
                    <dd>{number.format(queue[state])}</dd>
                  </div>)}
                </dl>
              </div>)}
            </div>
          </section>
          <div className="devauto-columns">
            <section className="panel portal-work-section" aria-labelledby="devauto-confirmations">
              <h2 id="devauto-confirmations">{t('devauto.confirmations')}</h2>
              {data.confirmations === null ? <p>{t('devauto.noConfirmationSource')}</p> : <>
                <p>{t('devauto.pending', { count: data.confirmation_pending ?? 0 })}</p>
                {data.confirmations.length > 0 && <ul className="portal-work-list">
                  {data.confirmations.map((item) => <li key={item.id}>{item.id} · {t(`devauto.confirmationState.${item.status}`)}</li>)}
                </ul>}
              </>}
            </section>
            <section className="panel portal-work-section" aria-labelledby="devauto-patrol">
              <h2 id="devauto-patrol">{t('devauto.patrol')}</h2>
              <p>{t('devauto.stale', { count: data.stale_running })}</p>
              <p>{t('devauto.observed', { date: date.format(new Date(data.observed_at)) })}</p>
            </section>
          </div>
          <section className="panel portal-work-section" aria-labelledby="devauto-tasks">
            <h2 id="devauto-tasks">{t('devauto.tasks')}</h2>
            {data.tasks.length === 0 ? <p>{t('devauto.noTasks')}</p> :
              <ul className="portal-work-list devauto-tasks">
                {data.tasks.map((task) => <li key={`${task.lane}:${task.reference}:${task.status}:${task.updated_at}`}>
                  <strong>{task.reference}</strong>
                  <span>{t(`devauto.lane.${task.lane}`)}</span>
                  <span>{t(`devauto.state.${task.status}`)}</span>
                  <time dateTime={task.updated_at}>{date.format(new Date(task.updated_at))}</time>
                </li>)}
              </ul>}
          </section>
        </>}
      </ReadState>
    </div>
  )
}
