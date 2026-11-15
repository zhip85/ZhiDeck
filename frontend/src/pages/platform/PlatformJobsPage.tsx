import { useCallback, useEffect, useState } from 'react'
import { ChevronLeft, ChevronRight, RefreshCw } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import type { PlatformJob } from '../../types'

type JobPage = { items: PlatformJob[]; total: number; limit: number; offset: number }

const PAGE_SIZE = 50
const STATUSES = ['queued', 'running', 'succeeded', 'dead'] as const
const ATTENTION = 'queued,running,dead'
const RETRYABLE = ['dead', 'failed', 'succeeded']
const KINDS = [
  'approvals.apply', 'approvals.sweep', 'audit.retention', 'auth.release_locks', 'capabilities.mcp_health', 'channels.health',
  'conversations.end_inactive', 'conversations.retention', 'conversations.score', 'events.dispatch', 'gateway.delete_model',
  'gateway.reconcile_access', 'gateway.sync_environment', 'gateway.sync_model', 'gateway.sync_tenant_access', 'keys.expiry_notice',
  'kms.reencrypt', 'kms.rotate_master', 'kms.rotate_tenant_dek', 'knowledge.delete_datasets', 'knowledge.delete_engine_documents',
  'knowledge.ensure_datasets', 'knowledge.expire_faqs', 'knowledge.fetch_url', 'knowledge.poll_document', 'knowledge.poll_faq',
  'knowledge.push_faq', 'knowledge.rebuild_datasets', 'knowledge.reconcile', 'knowledge.sweep_documents', 'knowledge.upload_document',
  'mail.send', 'memory.extract', 'memory.retention', 'notifications.digest', 'notifications.send', 'portal.reclaim_idle_seats',
  'probe.run', 'runtime.execute', 'skills.security_check', 'tenants.auto_lifecycle', 'testcases.run', 'traces.retention',
  'usage.month_rollover', 'usage.sync', 'webhooks.deliver',
] as const

/** Background jobs (the Worker's queue): what ran, what failed and why, and a retry for finished or dead jobs. */
export function PlatformJobsPage() {
  const { t } = useTranslation('platform')
  const [jobs, setJobs] = useState<PlatformJob[]>([])
  const [total, setTotal] = useState(0)
  const [offset, setOffset] = useState(0)
  const [status, setStatus] = useState(ATTENTION)
  const [kind, setKind] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  const kindName = (value: string) => t(`jobsPage.kinds.${value.replace(/\./g, '_')}`, { defaultValue: value })

  const load = useCallback(async () => {
    setLoading(true)
    const query = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) })
    if (status) query.set('status', status)
    if (kind) query.set('kind', kind)
    try {
      const result = await apiRequest<JobPage>(`/api/v1/platform/jobs?${query.toString()}`)
      setJobs(result.items)
      setTotal(result.total)
      setError('')
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('jobsPage.loadFailed'))
    } finally {
      setLoading(false)
    }
  }, [kind, offset, status, t])

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loads the list whenever a filter or the page changes
    void load()
  }, [load])

  const retry = async (job: PlatformJob) => {
    try {
      await apiRequest(`/api/v1/platform/jobs/${job.id}/retry`, { method: 'POST' })
      await load()
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('jobsPage.retryFailed'))
    }
  }

  const changeFilter = (apply: () => void) => { apply(); setOffset(0) }
  const last = Math.min(offset + PAGE_SIZE, total)

  return <section className="settings-page">
    <div className="page-heading">
      <div><p className="section-kicker">{t('jobsPage.kicker')}</p><h1>{t('jobsPage.title')}</h1><p>{t('jobsPage.intro')}</p></div>
      <button className="secondary-button" type="button" onClick={() => void load()}><RefreshCw size={15} />{t('jobsPage.refresh')}</button>
    </div>
    <div className="filter-row">
      <label>{t('jobsPage.status')}
        <select value={status} onChange={(event) => changeFilter(() => setStatus(event.target.value))}>
          <option value={ATTENTION}>{t('jobsPage.statusAttention')}</option>
          <option value="">{t('jobsPage.statusAll')}</option>
          {STATUSES.map((value) => <option key={value} value={value}>{t(`jobsPage.statuses.${value}`)}</option>)}
        </select>
      </label>
      <label>{t('jobsPage.kind')}
        <select value={kind} onChange={(event) => changeFilter(() => setKind(event.target.value))}>
          <option value="">{t('jobsPage.kindAll')}</option>
          {KINDS.map((value) => <option key={value} value={value}>{kindName(value)}</option>)}
        </select>
      </label>
      <span className="wizard-muted">{total > 0 ? t('jobsPage.range', { from: offset + 1, to: last, total }) : ''}</span>
    </div>
    {loading ? <p>{t('jobsPage.loading')}</p> : error ? <p className="form-error" role="alert">{error}</p> : (
      <div className="table-wrap">
        <table className="data-table">
          <thead><tr>
            <th>{t('jobsPage.columns.kind')}</th><th>{t('jobsPage.columns.status')}</th><th>{t('jobsPage.columns.attempts')}</th>
            <th>{t('jobsPage.columns.runAfter')}</th><th>{t('jobsPage.columns.finishedAt')}</th><th>{t('jobsPage.columns.error')}</th><th />
          </tr></thead>
          <tbody>
            {jobs.length === 0 ? <tr><td colSpan={7}>{status === ATTENTION ? t('jobsPage.emptyAttention') : t('jobsPage.empty')}</td></tr> : jobs.map((job) => (
              <tr key={job.id}>
                <td><strong>{kindName(job.kind)}</strong><br /><small className="wizard-muted">{job.kind}</small></td>
                <td><span className={`job-status ${job.status}`}>{(STATUSES as readonly string[]).includes(job.status) ? t(`jobsPage.statuses.${job.status}`) : job.status}</span></td>
                <td>{job.attempts}/{job.max_attempts}</td>
                <td>{new Date(job.run_after).toLocaleString()}</td>
                <td>{job.finished_at ? new Date(job.finished_at).toLocaleString() : '—'}</td>
                <td className="job-error">{job.last_error ? <details><summary>{job.last_error.slice(0, 60)}{job.last_error.length > 60 ? '…' : ''}</summary><pre>{job.last_error}</pre></details> : '—'}</td>
                <td>{RETRYABLE.includes(job.status) && <button className="text-button" type="button" onClick={() => void retry(job)}>{t('jobsPage.retry')}</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )}
    {total > PAGE_SIZE && (
      <div className="platform-pager">
        <button className="secondary-button" disabled={offset === 0} type="button" onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}><ChevronLeft size={15} />{t('jobsPage.prev')}</button>
        <button className="secondary-button" disabled={offset + PAGE_SIZE >= total} type="button" onClick={() => setOffset(offset + PAGE_SIZE)}>{t('jobsPage.next')}<ChevronRight size={15} /></button>
      </div>
    )}
  </section>
}
