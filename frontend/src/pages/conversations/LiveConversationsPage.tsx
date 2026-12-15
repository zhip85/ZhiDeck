import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import { apiRequest } from '../../api'
import { EnvironmentFilter } from '../../components/EnvironmentFilter'
import { formatRelativeTime } from '../../i18n/format'
import type { TenantEnvironmentName } from '../../types'
import { qualityBand } from './quality'

import type { Status } from './quality'
const STATUSES: Status[] = ['in_progress', 'handoff', 'resolved', 'abandoned']
const RANGES = ['1h', '24h', '7d', '30d'] as const
const REFRESH_MS = 10_000 // OPS-002: running conversations refresh every 10 seconds

type Row = { id: string; assistant_id: string; assistant_name: string; user_label: string; channel: string; intent: string | null; quality_score: number | null; latency_ms: number | null; status: Status; turns: number; started_at: string; last_active_at: string }
type Page = { items: Row[]; total: number; limit: number; offset: number; counts: Record<Status, number> }
type Step = { name: string; status: string; duration_ms: number | null; detail: string | null }
type Preview = { id: string; status: Status; started_at: string; user_label: string; channel: string; country: string | null; last_question: string | null; run_id: string | null; trace_available: boolean; steps: Step[] }

const PAGE = 30
const seconds = (ms: number | null) => (ms === null ? '—' : ms < 1000 ? `${ms}ms` : `${(ms / 1000).toFixed(1)}s`)

/** Live conversations (OPS-001–005): everything the caller may see, newest activity first, with a side preview of the latest turn. */
export function LiveConversationsPage({ tenantId, environments }: { tenantId: string; environments: TenantEnvironmentName[] }) {
  const { t } = useTranslation('live')
  const navigate = useNavigate()
  const [environment, setEnvironment] = useState<TenantEnvironmentName>('production')
  const [rows, setRows] = useState<Page | null>(null)
  const [assistants, setAssistants] = useState<{ id: string; name: string }[]>([])
  const [q, setQ] = useState('')
  const [picked, setPicked] = useState<string[]>([])
  const [range, setRange] = useState<(typeof RANGES)[number]>('24h')
  const [channel, setChannel] = useState('')
  const [status, setStatus] = useState<Status | ''>('')
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState<string | null>(null)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [error, setError] = useState('')
  const latest = useRef(0)

  const query = useCallback(() => {
    const params = new URLSearchParams({ range, environment, limit: String(PAGE), offset: String(offset) })
    if (q.trim()) params.set('q', q.trim())
    picked.forEach((id) => params.append('assistant_ids', id))
    if (channel) params.set('channel', channel)
    if (status) params.set('status', status)
    return params
  }, [q, picked, range, channel, status, environment, offset])

  const load = useCallback(() => {
    const ticket = ++latest.current
    apiRequest<Page>(`/api/v1/live-conversations?${query()}`, {}, tenantId)
      .then((value) => { if (ticket === latest.current) { setRows(value); setError('') } })
      .catch((failure: Error) => { if (ticket === latest.current) setError(failure.message) })
  }, [query, tenantId])

  useEffect(load, [load])
  useEffect(() => {
    // Only conversations that are running need to be polled; the page does not hammer the API otherwise.
    if (!rows?.counts.in_progress) return undefined
    const timer = window.setInterval(load, REFRESH_MS)
    return () => window.clearInterval(timer)
  }, [rows?.counts.in_progress, load])
  useEffect(() => {
    apiRequest<{ items: { id: string; name: string }[] }>('/api/v1/assistants?limit=100&sort=name_asc', {}, tenantId).then((value) => setAssistants(value.items)).catch(() => setAssistants([]))
  }, [tenantId])
  useEffect(() => {
    if (!selected) return
    let active = true
    apiRequest<Preview>(`/api/v1/live-conversations/${selected}/preview`, {}, tenantId).then((value) => active && setPreview(value)).catch(() => active && setPreview(null))
    return () => { active = false }
  }, [selected, tenantId])

  function changeEnvironment(value: TenantEnvironmentName) {
    latest.current += 1
    setRows(null)
    setSelected(null)
    setPreview(null)
    setError('')
    setOffset(0)
    setEnvironment(value)
  }

  const channels = ['website', 'h5', 'api', 'whatsapp', 'wechat']
  const reset = <T,>(set: (value: T) => void) => (value: T) => { set(value); setOffset(0) }
  const pages = rows ? Math.max(1, Math.ceil(rows.total / PAGE)) : 1

  return (
    <section className="audit-page live-page">
      <div className="welcome-row audit-heading"><div><div className="eyebrow"><span className="eyebrow-dot" />{t('eyebrow')}</div><h1>{t('title')}</h1><p>{t('subtitle')}</p></div></div>
      <div className="live-toolbar">
        <EnvironmentFilter environments={environments} onChange={changeEnvironment} value={environment} />
        <input aria-label={t('search')} onChange={(event) => reset(setQ)(event.target.value)} placeholder={t('search')} value={q} />
        <select aria-label={t('assistants')} multiple onChange={(event) => reset(setPicked)([...event.target.selectedOptions].map((option) => option.value))} size={1} value={picked}>
          {assistants.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
        <select aria-label={t('range')} onChange={(event) => reset(setRange)(event.target.value as (typeof RANGES)[number])} value={range}>{RANGES.map((item) => <option key={item} value={item}>{t(`ranges.${item}`)}</option>)}</select>
        <select aria-label={t('channel')} onChange={(event) => reset(setChannel)(event.target.value)} value={channel}><option value="">{t('allChannels')}</option>{channels.map((item) => <option key={item} value={item}>{item}</option>)}</select>
      </div>
      <div className="live-status-bar" role="group" aria-label={t('status')}>
        <button aria-pressed={status === ''} className={status === '' ? 'selected' : ''} onClick={() => reset(setStatus)('')} type="button">{t('all')}</button>
        {STATUSES.map((item) => <button aria-pressed={status === item} className={`${status === item ? 'selected ' : ''}live-${item}`} key={item} onClick={() => reset(setStatus)(item)} type="button">{t(`statuses.${item}`)} <b>{rows?.counts[item] ?? 0}</b></button>)}
      </div>
      {error && <div className="members-error" role="alert">{error} <button className="text-button" onClick={load} type="button">{t('retry')}</button></div>}
      {!rows && !error && <p role="status">{t('loading')}</p>}
      <div className="live-layout">
        <div className="audit-table-card">
          {rows && rows.items.length === 0 ? <div className="audit-empty">{t('empty')}</div> : (
            <div className="audit-table-scroll">
              <table className="audit-table">
                <thead><tr><th>{t('columns.conversation')}</th><th>{t('columns.assistant')}</th><th>{t('columns.channel')}</th><th>{t('columns.intent')}</th><th>{t('columns.quality')}</th><th>{t('columns.latency')}</th><th>{t('columns.status')}</th></tr></thead>
                <tbody>
                  {rows?.items.map((row) => (
                    <tr aria-selected={selected === row.id} className={`trace-row${selected === row.id ? ' selected' : ''}`} key={row.id} onClick={() => setSelected(row.id)} onDoubleClick={() => navigate(`/conversations/${row.id}`)} onKeyDown={(event) => { if (event.key === 'Enter') navigate(`/conversations/${row.id}`); if (event.key === ' ') { event.preventDefault(); setSelected(row.id) } }} tabIndex={0}>
                      <td><strong>{row.user_label}</strong><small className="platform-tenant-slug">{row.id.slice(0, 8)} · {formatRelativeTime(row.last_active_at)}</small></td>
                      <td>{row.assistant_name}</td>
                      <td>{row.channel}</td>
                      <td>{row.intent ?? '—'}</td>
                      <td>{row.quality_score === null ? '—' : <span className={`quality quality-${qualityBand(row.quality_score)}`}>{row.quality_score}</span>}</td>
                      <td>{seconds(row.latency_ms)}</td>
                      <td><span className={`live-pill live-${row.status}`}>{t(`statuses.${row.status}`)}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="audit-pagination">
            <span>{t('page', { page: Math.floor(offset / PAGE) + 1, pages })}</span>
            <div>
              <button className="secondary-button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))} type="button">{t('prev')}</button>
              <button className="secondary-button" disabled={!rows || offset + PAGE >= rows.total} onClick={() => setOffset(offset + PAGE)} type="button">{t('next')}</button>
            </div>
          </div>
        </div>
        {selected && preview && preview.id === selected && (
          <aside aria-label={t('preview.title')} className="live-preview">
            <header><span className={`live-pill live-${preview.status}`}>{t(`statuses.${preview.status}`)}</span><code>{preview.id.slice(0, 8)}</code><small>{formatRelativeTime(preview.started_at)}</small></header>
            <p className="live-user"><span className="profile-avatar">{preview.user_label.slice(0, 1).toUpperCase()}</span><strong>{preview.user_label}</strong><small>{preview.channel}{preview.country ? ` · ${preview.country}` : ''}</small></p>
            {preview.last_question && <blockquote>{preview.last_question}</blockquote>}
            <h3>{t('preview.steps')}</h3>
            <ol className="live-steps">
              {preview.steps.map((step) => <li key={step.name}><span>{t(`stages.${step.name}`, step.name)}</span><small>{step.status === 'completed' ? (step.detail ?? t('preview.done')) : step.status === 'failed' ? t('preview.failed') : t('preview.running')}</small><em>{seconds(step.duration_ms)}</em></li>)}
              {preview.steps.length === 0 && <li className="wizard-muted">{t('preview.noSteps')}</li>}
            </ol>
            <div className="live-preview-actions">
              <Link className="primary-button" to={`/conversations/${preview.id}`}>{t('preview.open')}</Link>
              {preview.trace_available && preview.run_id && <Link className="secondary-button" to={`/traces?q=${preview.run_id}`}>{t('preview.trace')}</Link>}
            </div>
          </aside>
        )}
      </div>
    </section>
  )
}
