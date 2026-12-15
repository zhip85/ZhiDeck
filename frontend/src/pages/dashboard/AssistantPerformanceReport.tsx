import { useEffect, useMemo, useState } from 'react'
import { ArrowLeft, Download, RefreshCw } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import type { TenantEnvironmentName, TenantMembership } from '../../types'
import { DashboardFiltersBar } from './DashboardFilters'
import { filterQuery, rangeForPreset } from './dateUtils'
import type { DashboardFilters as FilterOptions, DashboardReport, RangePreset } from './types'

function csvCell(value: string | number | null) {
  const raw = value === null ? '' : String(value)
  const guarded = /^[=+\-@]/.test(raw) ? `'${raw}` : raw
  return `"${guarded.replaceAll('"', '""')}"`
}

function downloadReport(report: DashboardReport, startDate: string, endDate: string, t: (key: string) => string) {
  const header = [
    t('report.section'), t('report.dateOrAssistant'), t('metrics.conversations'), t('report.ended'),
    t('metrics.resolved'), t('metrics.resolutionRate'), t('metrics.handoff'), t('metrics.abandoned'), t('metrics.activeUsers'),
    t('metrics.points'), t('report.calls'), t('metrics.successRate'), t('metrics.firstToken'),
  ]
  const rows = [
    header,
    ...report.daily.map((day) => [
      t('report.dailySection'), day.day, day.conversations, day.ended, day.resolved, day.ended ? day.resolved / day.ended * 100 : null, day.handoff,
      day.abandoned, day.active_users, day.points, day.call_count, day.success_rate, day.average_first_token_ms,
    ]),
    ...report.assistants.map((assistant) => [
      t('report.assistantSection'), assistant.name, assistant.conversations, assistant.ended, assistant.resolved, assistant.resolution_rate,
      assistant.handoff, assistant.abandoned, assistant.active_users, assistant.points, assistant.call_count,
      assistant.success_rate, assistant.average_first_token_ms,
    ]),
  ]
  const csv = `\uFEFF${rows.map((row) => row.map(csvCell).join(',')).join('\r\n')}`
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `assistant-performance_${startDate}_${endDate}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1_000)
}

function displayNumber(value: number | null | undefined, locale: string) {
  return value === null || value === undefined ? '—' : value.toLocaleString(locale, { maximumFractionDigits: 1 })
}

function displayPoints(value: string | null | undefined, locale: string) {
  if (!value) return '—'
  const amount = Number(value)
  return Number.isFinite(amount) ? amount.toLocaleString(locale, { maximumFractionDigits: 1 }) : '—'
}

export function AssistantPerformanceReport({ tenant }: { tenant: TenantMembership }) {
  const { t, i18n } = useTranslation('dashboard')
  const [searchParams, setSearchParams] = useSearchParams()
  const [environment, setEnvironment] = useState<TenantEnvironmentName>(
    () => tenant.environments.find((value) => value === searchParams.get('environment')) ?? 'production',
  )
  const tenantId = tenant.id
  const timezone = tenant.timezone
  const [filters, setFilters] = useState<FilterOptions | null>(null)
  const [report, setReport] = useState<DashboardReport | null>(null)
  const [filterError, setFilterError] = useState('')
  const [reportError, setReportError] = useState('')
  const [loading, setLoading] = useState(true)
  const [retryTick, setRetryTick] = useState(0)
  const requestedPreset = searchParams.get('range')
  const presets: RangePreset[] = ['today', '7d', '30d', '90d', 'custom']
  const [preset, setPreset] = useState<RangePreset>(
    presets.includes(requestedPreset as RangePreset) ? requestedPreset as RangePreset : searchParams.has('start_date') ? 'custom' : '30d',
  )
  const initialRange = rangeForPreset('30d', timezone)
  const [startDate, setStartDate] = useState(searchParams.get('start_date') || initialRange[0])
  const [endDate, setEndDate] = useState(searchParams.get('end_date') || initialRange[1])
  const [organizationId, setOrganizationId] = useState(searchParams.get('organization_id') || '')
  const [assistantId, setAssistantId] = useState(searchParams.get('assistant_id') || '')
  const query = useMemo(() => filterQuery(startDate, endDate, organizationId, assistantId), [startDate, endDate, organizationId, assistantId])
  const requestQuery = useMemo(() => {
    const params = new URLSearchParams(query)
    params.set('environment', environment)
    return params.toString()
  }, [environment, query])

  useEffect(() => {
    let active = true
    apiRequest<FilterOptions>('/api/v1/dashboard/filters', {}, tenantId, true)
      .then((result) => { if (active) { setFilters(result); setFilterError('') } })
      .catch((requestError: Error) => { if (active) setFilterError(requestError.message || t('loadFailed')) })
    return () => { active = false }
  }, [tenantId, retryTick, t])

  useEffect(() => {
    let active = true
    apiRequest<DashboardReport>(`/api/v1/dashboard/report?${requestQuery}`, {}, tenantId, true)
      .then((result) => { if (active) { setReport(result); setReportError('') } })
      .catch((requestError: Error) => {
        if (active) {
          setReport(null)
          setReportError(requestError.message || t('loadFailed'))
        }
      })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [tenantId, requestQuery, retryTick, t])

  useEffect(() => {
    if (!startDate || !endDate) return
    const params = new URLSearchParams(query)
    params.set('range', preset)
    params.set('environment', environment)
    setSearchParams(params, { replace: true })
  }, [query, preset, startDate, endDate, environment, setSearchParams])

  function changePreset(next: RangePreset) {
    setPreset(next)
    if (next !== 'custom') {
      const [start, end] = rangeForPreset(next, timezone)
      if (start !== startDate || end !== endDate) setLoading(true)
      setStartDate(start)
      setEndDate(end)
    }
  }

  const locale = i18n.language
  const error = filterError || reportError
  return (
    <section className="dashboard-page dashboard-report-page">
      <header className="dashboard-report-header">
        <div>
          <Link className="dashboard-back-link" to="/"><ArrowLeft size={15} />{t('report.back')}</Link>
          <span className="dashboard-kicker">{t('report.kicker')}</span>
          <h1>{t('report.title')}</h1>
          <p>{t('report.subtitle', { timezone })}</p>
        </div>
        <button className="primary-button" disabled={!report || loading} onClick={() => report && downloadReport(report, startDate, endDate, t)} type="button">
          <Download size={16} />{t('report.export')}
        </button>
      </header>

      <DashboardFiltersBar
        assistantId={assistantId}
        endDate={endDate}
        environment={environment}
        environments={tenant.environments}
        filters={filters}
        onEnvironment={(value) => {
          setReport(null)
          setReportError('')
          setLoading(true)
          setEnvironment(value)
        }}
        onEndDate={(value) => { setLoading(true); setEndDate(value); setPreset('custom') }}
        onOrganization={(value) => { setLoading(true); setOrganizationId(value); setAssistantId('') }}
        onPreset={changePreset}
        onStartDate={(value) => { setLoading(true); setStartDate(value); setPreset('custom') }}
        onAssistant={(value) => { setLoading(true); setAssistantId(value) }}
        organizationId={organizationId}
        preset={preset}
        startDate={startDate}
      />

      {!loading && error && <div className="dashboard-error" role="alert">{error}<button className="text-button" onClick={() => { setLoading(true); setRetryTick((value) => value + 1) }} type="button">{t('retry')}</button></div>}
      <section className="dashboard-panel dashboard-report-panel">
        <div className="dashboard-panel-heading">
          <div><span className="dashboard-kicker">{t('report.dailySection')}</span><h2>{t('report.dailyTitle')}</h2></div>
          {loading && <RefreshCw className="dashboard-loading-icon" size={16} />}
        </div>
        {report && <div className="dashboard-table-scroll"><table className="dashboard-data-table">
          <thead><tr>
            <th>{t('report.date')}</th><th>{t('metrics.conversations')}</th><th>{t('metrics.resolved')}</th>
            <th>{t('metrics.resolutionRate')}</th><th>{t('metrics.handoff')}</th><th>{t('metrics.abandoned')}</th><th>{t('metrics.activeUsers')}</th>
            <th>{t('metrics.points')}</th><th>{t('report.calls')}</th><th>{t('metrics.successRate')}</th><th>{t('metrics.firstToken')}</th>
          </tr></thead>
          <tbody>{report.daily.map((day) => <tr key={day.day}>
            <td>{day.day}</td><td>{displayNumber(day.conversations, locale)}</td><td>{displayNumber(day.resolved, locale)}</td>
            <td>{day.ended ? `${(day.resolved / day.ended * 100).toFixed(1)}%` : '—'}</td>
            <td>{displayNumber(day.handoff, locale)}</td><td>{displayNumber(day.abandoned, locale)}</td><td>{displayNumber(day.active_users, locale)}</td>
            <td>{displayPoints(day.points, locale)}</td><td>{displayNumber(day.call_count, locale)}</td>
            <td>{day.success_rate === null ? '—' : `${day.success_rate.toFixed(1)}%`}</td>
            <td>{day.average_first_token_ms === null ? '—' : `${Math.round(day.average_first_token_ms)} ms`}</td>
          </tr>)}</tbody>
        </table></div>}
        {!report && !loading && !reportError && <p className="dashboard-empty">{t('report.noData')}</p>}
      </section>

      <section className="dashboard-panel dashboard-report-panel">
        <div className="dashboard-panel-heading"><div><span className="dashboard-kicker">{t('report.assistantSection')}</span><h2>{t('report.assistantTitle')}</h2></div></div>
        {report && report.assistants.length > 0 ? <div className="dashboard-table-scroll"><table className="dashboard-data-table">
          <thead><tr>
            <th>{t('report.assistant')}</th><th>{t('metrics.conversations')}</th><th>{t('metrics.resolved')}</th>
            <th>{t('metrics.resolutionRate')}</th><th>{t('metrics.handoff')}</th><th>{t('metrics.abandoned')}</th><th>{t('metrics.activeUsers')}</th>
            <th>{t('metrics.points')}</th><th>{t('report.calls')}</th><th>{t('metrics.successRate')}</th><th>{t('metrics.firstToken')}</th>
          </tr></thead>
          <tbody>{report.assistants.map((assistant) => <tr key={assistant.id}>
            <td><Link to={`/assistants/${assistant.id}`}>{assistant.name}</Link></td>
            <td>{displayNumber(assistant.conversations, locale)}</td><td>{displayNumber(assistant.resolved, locale)}</td>
            <td>{assistant.resolution_rate === null ? '—' : `${assistant.resolution_rate.toFixed(1)}%`}</td>
            <td>{displayNumber(assistant.handoff, locale)}</td><td>{displayNumber(assistant.abandoned, locale)}</td>
            <td>{displayNumber(assistant.active_users, locale)}</td><td>{displayPoints(assistant.points, locale)}</td>
            <td>{displayNumber(assistant.call_count, locale)}</td><td>{assistant.success_rate === null ? '—' : `${assistant.success_rate.toFixed(1)}%`}</td>
            <td>{assistant.average_first_token_ms === null ? '—' : `${Math.round(assistant.average_first_token_ms)} ms`}</td>
          </tr>)}</tbody>
        </table></div> : report && <p className="dashboard-empty">{t('report.noData')}</p>}
      </section>
      <p className="dashboard-report-note">{t('report.historicalNote')}</p>
    </section>
  )
}
