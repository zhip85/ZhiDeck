import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Activity,
  ArrowDownRight,
  ArrowRight,
  ArrowUpRight,
  Bot,
  ChartColumnIncreasing,
  Clock3,
  Download,
  FileText,
  RefreshCw,
  Sparkles,
  Users,
} from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { formatRelativeTime } from '../../i18n/format'
import type { CurrentUser, TenantEnvironmentName, TenantMembership } from '../../types'
import { AssistantCreateDialog } from '../assistants/AssistantCreateDialog'
import type { AssistantSummary } from '../assistants/types'
import { DashboardFiltersBar } from './DashboardFilters'
import { delta, filterQuery, rangeForPreset } from './dateUtils'
import type { DashboardAssistant, DashboardFilters as FilterOptions, DashboardOverview, RangePreset } from './types'

function number(value: number | null | undefined, locale: string) {
  return value === null || value === undefined ? '—' : value.toLocaleString(locale, { maximumFractionDigits: 1 })
}

function points(value: number | string | null | undefined, locale: string) {
  if (value === null || value === undefined) return '—'
  const amount = Number(value)
  if (!Number.isFinite(amount)) return '—'
  if (amount >= 1_000_000) return `${(amount / 1_000_000).toLocaleString(locale, { maximumFractionDigits: 2 })}M`
  if (amount >= 10_000) return `${(amount / 1_000).toLocaleString(locale, { maximumFractionDigits: 1 })}K`
  return amount.toLocaleString(locale, { maximumFractionDigits: 1 })
}

function periodGreeting(timezone: string, clock: Date) {
  const parts = new Intl.DateTimeFormat('en', { timeZone: timezone, hour: 'numeric', hourCycle: 'h23' }).formatToParts(clock)
  const hour = Number(parts.find((item) => item.type === 'hour')?.value ?? 0)
  return hour >= 5 && hour < 12 ? 'morning' : hour >= 12 && hour < 18 ? 'afternoon' : 'evening'
}

function dateLabel(value: string, locale: string) {
  return new Intl.DateTimeFormat(locale, { timeZone: 'UTC', weekday: 'long', month: 'long', day: 'numeric' }).format(new Date(`${value}T12:00:00Z`))
}

function MetricCard({
  label,
  value,
  change,
  icon,
  lowerIsBetter = false,
  t,
}: {
  label: string
  value: string
  change: number | null
  icon: React.ReactNode
  lowerIsBetter?: boolean
  t: (key: string, options?: Record<string, unknown>) => string
}) {
  const favorable = change !== null && (lowerIsBetter ? change < 0 : change > 0)
  const unfavorable = change !== null && (lowerIsBetter ? change > 0 : change < 0)
  return (
    <article className="dashboard-metric">
      <div className="dashboard-metric-heading"><span>{label}</span><span className="dashboard-metric-icon">{icon}</span></div>
      <strong className="dashboard-metric-value">{value}</strong>
      <div className="dashboard-metric-foot">
        {change === null ? <span className="dashboard-delta neutral">{t('comparison.none')}</span> : (
          <span className={`dashboard-delta ${favorable ? 'positive' : unfavorable ? 'negative' : 'neutral'}`}>
            {change > 0 ? <ArrowUpRight size={13} /> : change < 0 ? <ArrowDownRight size={13} /> : null}
            {Math.abs(change).toLocaleString(undefined, { maximumFractionDigits: 1 })}%
          </span>
        )}
        <span>{t('comparison.previousPeriod')}</span>
      </div>
    </article>
  )
}

function groupedDays(daily: DashboardOverview['daily'], weekly: boolean) {
  const groups: DashboardOverview['daily'][] = []
  for (let index = 0; index < daily.length; index += weekly ? 7 : 1) {
    groups.push(daily.slice(index, index + (weekly ? 7 : 1)))
  }
  return groups.map((group) => {
    const first = group[0]
    const conversations = group.reduce((sum, item) => sum + item.conversations, 0)
    const ended = group.reduce((sum, item) => sum + item.ended, 0)
    const resolved = group.reduce((sum, item) => sum + item.resolved, 0)
    return {
      label: first.day.slice(5),
      conversations,
      ended,
      resolved,
      resolutionRate: ended ? resolved / ended * 100 : null,
    }
  })
}

function PerformanceChart({
  daily,
  mode,
  onMode,
  t,
}: {
  daily: DashboardOverview['daily']
  mode: 'conversations' | 'resolution'
  onMode: (mode: 'conversations' | 'resolution') => void
  t: (key: string, options?: Record<string, unknown>) => string
}) {
  const weekly = daily.length > 31
  const data = groupedDays(daily, weekly)
  const peak = Math.max(1, ...data.map((item) => item.conversations))
  const plot = data.flatMap((item, index) => item.resolutionRate === null ? [] : [{
    ...item,
    x: data.length < 2 ? 50 : index / (data.length - 1) * 100,
    y: 100 - item.resolutionRate,
  }])
  const points = plot.map((item) => `${item.x},${item.y}`).join(' ')

  return (
    <section className="dashboard-panel dashboard-chart-panel">
      <div className="dashboard-panel-heading">
        <div><span className="dashboard-kicker">{t('trend.kicker')}</span><h2>{t('trend.title')}</h2></div>
        <div className="dashboard-chart-switch" role="group" aria-label={t('trend.label')}>
          <button aria-pressed={mode === 'conversations'} onClick={() => onMode('conversations')} type="button">{t('trend.conversations')}</button>
          <button aria-pressed={mode === 'resolution'} onClick={() => onMode('resolution')} type="button">{t('trend.resolution')}</button>
        </div>
      </div>
      {data.some((item) => item.conversations > 0 || item.ended > 0) ? (
        <div className={`dashboard-chart ${mode === 'resolution' ? 'line-mode' : ''}`}>
          {mode === 'conversations' ? (
            <div className="dashboard-bars" role="img" aria-label={t('trend.conversationChart')}>
              {data.map((item, index) => (
                <div className="dashboard-bar-column" key={`${item.label}-${index}`}>
                  <span className="dashboard-bar-value">{item.conversations || ''}</span>
                  <div className="dashboard-bar-track" title={t('trend.barTitle', { date: item.label, count: item.conversations, resolved: item.resolved })}>
                    <span className="dashboard-bar-pair">
                      <i className="conversation-bar" style={{ height: `${Math.max(item.conversations ? 5 : 0, item.conversations / peak * 100)}%` }} />
                      <i className="resolved-bar" style={{ height: `${Math.max(item.resolved ? 5 : 0, item.resolved / peak * 100)}%` }} />
                    </span>
                  </div>
                  <small>{item.label}</small>
                </div>
              ))}
            </div>
          ) : (
            <>
              <svg className="dashboard-line-chart" role="img" aria-label={t('trend.resolutionChart')} preserveAspectRatio="none" viewBox="0 0 100 100">
                <line x1="0" x2="100" y1="0" y2="0" />
                <line x1="0" x2="100" y1="50" y2="50" />
                <line x1="0" x2="100" y1="100" y2="100" />
                {points && <polyline points={points} />}
                {plot.map((item, index) => (
                  <circle cx={item.x} cy={item.y} key={`${item.label}-${index}`} r="1.25"><title>{t('trend.rateTitle', { date: item.label, rate: Math.round(item.resolutionRate ?? 0) })}</title></circle>
                ))}
              </svg>
              <div className="dashboard-chart-labels">{data.map((item, index) => <small key={`${item.label}-${index}`}>{item.label}</small>)}</div>
            </>
          )}
        </div>
      ) : <p className="dashboard-empty">{t('trend.empty')}</p>}
      <div className="dashboard-chart-legend">
        {mode === 'conversations' ? <>
          <span><i className="legend-bar" />{t('trend.conversations')}</span>
          <span><i className="legend-bar resolved" />{t('metrics.resolved')}</span>
        </> : <span><i className="legend-line" />{t('trend.resolution')}</span>}
        {weekly && <span>{t('trend.weekly')}</span>}
      </div>
    </section>
  )
}

function AssistantTable({ assistants, locale, t }: {
  assistants: DashboardAssistant[]
  locale: string
  t: (key: string, options?: Record<string, unknown>) => string
}) {
  return (
    <section className="dashboard-panel dashboard-top-panel">
      <div className="dashboard-panel-heading">
        <div><span className="dashboard-kicker">{t('top.kicker')}</span><h2>{t('top.title')}</h2></div>
        <Link className="dashboard-text-link" to="/assistants">{t('top.all')} <ArrowRight size={14} /></Link>
      </div>
      {assistants.length === 0 ? <p className="dashboard-empty">{t('top.empty')}</p> : (
        <div className="dashboard-assistant-table">
          {assistants.map((assistant, index) => (
            <Link className="dashboard-assistant-row" key={assistant.id} to={`/assistants/${assistant.id}`}>
              <span className={`dashboard-rank rank-${index + 1}`}>{String(index + 1).padStart(2, '0')}</span>
              <span className="dashboard-assistant-identity"><span className="dashboard-agent-mark"><Bot size={16} /></span><span><strong>{assistant.name}</strong><small>{t(`status.${assistant.status}`, { defaultValue: assistant.status })}</small></span></span>
              <span className="dashboard-assistant-volume"><strong>{number(assistant.conversations, locale)}</strong><small>{t('top.conversations')}</small></span>
              <span className="dashboard-assistant-resolution"><strong>{assistant.resolution_rate === null ? '—' : `${Math.round(assistant.resolution_rate)}%`}</strong><small>{t('top.resolution')}</small></span>
              <span className="dashboard-assistant-spark" aria-label={t('top.trend')} role="img">
                {assistant.trend.map((value, trendIndex) => {
                  const peak = Math.max(1, ...assistant.trend)
                  return <i key={trendIndex} style={{ height: `${Math.max(value ? 10 : 3, value / peak * 100)}%` }} />
                })}
              </span>
              <ArrowRight className="dashboard-row-arrow" size={15} />
            </Link>
          ))}
        </div>
      )}
    </section>
  )
}

export function Dashboard({ user, tenant }: { user: CurrentUser; tenant: TenantMembership | null }) {
  const { t, i18n } = useTranslation('dashboard')
  const tenantId = tenant?.id ?? ''
  const navigate = useNavigate()
  const timezone = tenant?.timezone ?? 'UTC'
  const locale = i18n.language
  const canEdit = Boolean(tenant?.access_mode === 'full' && tenant.permissions.includes('assistants:edit') && tenant.permissions.includes('assistants:view'))
  const [createOpen, setCreateOpen] = useState(false)
  const [createLoading, setCreateLoading] = useState(false)
  const [createError, setCreateError] = useState('')
  const [quota, setQuota] = useState<AssistantSummary['quota'] | null>(null)
  const [filters, setFilters] = useState<FilterOptions | null>(null)
  const [overview, setOverview] = useState<DashboardOverview | null>(null)
  const [filterError, setFilterError] = useState('')
  const [overviewError, setOverviewError] = useState('')
  const [filterRetryTick, setFilterRetryTick] = useState(0)
  const [refreshing, setRefreshing] = useState(true)
  const [refreshTick, setRefreshTick] = useState(0)
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null)
  const [clock, setClock] = useState(() => new Date())
  const [toast, setToast] = useState('')
  const manualRefresh = useRef(false)
  const [environment, setEnvironment] = useState<TenantEnvironmentName>('production')
  const [preset, setPreset] = useState<RangePreset>('30d')
  const [startDate, setStartDate] = useState(() => rangeForPreset('30d', timezone)[0])
  const [endDate, setEndDate] = useState(() => rangeForPreset('30d', timezone)[1])
  const [organizationId, setOrganizationId] = useState('')
  const [assistantId, setAssistantId] = useState('')
  const [chartMode, setChartMode] = useState<'conversations' | 'resolution'>('conversations')

  useEffect(() => {
    if (!tenantId) return
    let active = true
    apiRequest<FilterOptions>('/api/v1/dashboard/filters', {}, tenantId, true)
      .then((result) => { if (active) { setFilters(result); setFilterError('') } })
      .catch((requestError: Error) => { if (active) setFilterError(requestError.message || t('loadFailed')) })
    return () => { active = false }
  }, [tenantId, filterRetryTick, t])

  useEffect(() => {
    if (!tenantId) return
    let active = true
    const query = new URLSearchParams(filterQuery(startDate, endDate, organizationId, assistantId))
    query.set('environment', environment)
    apiRequest<DashboardOverview>(`/api/v1/dashboard/overview?${query.toString()}`, {}, tenantId, true)
      .then((result) => {
        if (!active) return
        setOverview(result)
        setOverviewError('')
        setLastUpdated(new Date())
        if (manualRefresh.current) {
          setToast(t('refreshComplete'))
          manualRefresh.current = false
        }
      })
      .catch((requestError: Error) => { if (active) { setOverview(null); setOverviewError(requestError.message || t('loadFailed')) } })
      .finally(() => { if (active) setRefreshing(false) })
    return () => { active = false }
  }, [tenantId, environment, startDate, endDate, organizationId, assistantId, refreshTick, t])

  useEffect(() => {
    const timer = window.setInterval(() => {
      if (preset !== 'custom') {
        const [start, end] = rangeForPreset(preset, timezone)
        setStartDate(start)
        setEndDate(end)
      }
      setRefreshing(true)
      setRefreshTick((value) => value + 1)
    }, 60_000)
    return () => window.clearInterval(timer)
  }, [preset, timezone])

  useEffect(() => {
    const timer = window.setInterval(() => setClock(new Date()), 30_000)
    return () => window.clearInterval(timer)
  }, [])

  useEffect(() => {
    if (!toast) return
    const timer = window.setTimeout(() => setToast(''), 3_000)
    return () => window.clearTimeout(timer)
  }, [toast])

  const current = overview?.current
  const previous = overview?.previous
  const error = filterError || overviewError || createError
  const reportQuery = new URLSearchParams(filterQuery(startDate, endDate, organizationId, assistantId))
  const today = overview?.end_date ?? endDate
  const greeting = useMemo(() => periodGreeting(timezone, clock), [timezone, clock])
  const date = today ? dateLabel(today, locale) : ''
  reportQuery.set('environment', environment)
  reportQuery.set('range', preset)
  const reportHref = `/reports/assistant-performance?${reportQuery.toString()}`
  const updatedLabel = lastUpdated ? (() => {
    const relative = new Intl.RelativeTimeFormat(locale, { numeric: 'auto' })
    const ageSeconds = Math.max(0, Math.floor((clock.getTime() - lastUpdated.getTime()) / 1_000))
    return ageSeconds < 60
      ? relative.format(-ageSeconds, 'second')
      : relative.format(-Math.max(1, Math.floor(ageSeconds / 60)), 'minute')
  })() : ''

  function changePreset(next: RangePreset) {
    setPreset(next)
    if (next !== 'custom') {
      const [start, end] = rangeForPreset(next, timezone)
      if (start !== startDate || end !== endDate) setRefreshing(true)
      setStartDate(start)
      setEndDate(end)
    }
  }

  async function openCreate() {
    if (!tenant) return
    setCreateLoading(true)
    setCreateError('')
    try {
      const summary = await apiRequest<AssistantSummary>('/api/v1/assistants/summary', {}, tenant.id)
      setQuota(summary.quota)
      setCreateOpen(true)
    } catch (requestError) {
      setCreateError(requestError instanceof Error ? requestError.message : t('loadFailed'))
    } finally {
      setCreateLoading(false)
    }
  }

  return (
    <section className="dashboard-page">
      <header className="dashboard-welcome">
        <div className="dashboard-welcome-copy">
          <div className="dashboard-date-line"><span className="dashboard-live-dot" />{date}</div>
          <h1>{t(`greeting.${greeting}`)}, {user.display_name}<span>.</span></h1>
          <p>{t('subtitle', { tenant: tenant?.name ?? '' })}</p>
        </div>
        <div className="dashboard-header-actions">
          <span className="dashboard-refresh-state">{refreshing || !lastUpdated ? t('refreshing') : t('updated', { time: updatedLabel })}</span>
          <button aria-label={t('refresh')} className="dashboard-icon-button" disabled={refreshing} onClick={() => { manualRefresh.current = true; setRefreshing(true); setRefreshTick((value) => value + 1) }} type="button"><RefreshCw size={16} /></button>
          {canEdit && <button className="primary-button" disabled={createLoading || !filters} onClick={() => void openCreate()} type="button"><Sparkles size={16} />{t('create')}</button>}
        </div>
      </header>
      {toast && <p className="dashboard-toast" role="status">{toast}</p>}

      <DashboardFiltersBar
        assistantId={assistantId}
        endDate={endDate}
        environment={environment}
        environments={tenant?.environments ?? []}
        filters={filters}
        onEnvironment={(value) => {
          setOverview(null)
          setOverviewError('')
          setLastUpdated(null)
          setRefreshing(true)
          setEnvironment(value)
        }}
        onEndDate={(value) => { setRefreshing(true); setEndDate(value); setPreset('custom') }}
        onOrganization={(value) => { setRefreshing(true); setOrganizationId(value); setAssistantId('') }}
        onPreset={changePreset}
        onStartDate={(value) => { setRefreshing(true); setStartDate(value); setPreset('custom') }}
        onAssistant={(value) => { setRefreshing(true); setAssistantId(value) }}
        organizationId={organizationId}
        preset={preset}
        startDate={startDate}
      />

      {error && <div className="dashboard-error" role="alert">{error}<button className="text-button" onClick={() => { setCreateError(''); setRefreshing(true); setFilterRetryTick((value) => value + 1); setRefreshTick((value) => value + 1) }} type="button">{t('retry')}</button></div>}

      <section className="dashboard-metrics-grid" aria-label={t('metrics.label')}>
        <MetricCard icon={<Activity size={17} />} label={t('metrics.conversations')} value={number(current?.conversations, locale)} change={delta(current?.conversations, previous?.conversations)} t={t} />
        <MetricCard icon={<ChartColumnIncreasing size={17} />} label={t('metrics.resolutionRate')} value={current?.ended ? `${(current.resolved / current.ended * 100).toFixed(1)}%` : '—'} change={delta(current?.ended ? current.resolved / current.ended * 100 : null, previous?.ended ? previous.resolved / previous.ended * 100 : null)} t={t} />
        <MetricCard icon={<Users size={17} />} label={t('metrics.activeUsers')} value={number(current?.active_users, locale)} change={delta(current?.active_users, previous?.active_users)} t={t} />
        <MetricCard icon={<Sparkles size={17} />} label={t('metrics.points')} value={points(current?.points, locale)} change={delta(Number(current?.points), Number(previous?.points))} t={t} />
        <MetricCard icon={<Clock3 size={17} />} label={t('metrics.firstToken')} value={current?.average_first_token_ms === null || current?.average_first_token_ms === undefined ? '—' : `${Math.round(current.average_first_token_ms)} ms`} change={delta(current?.average_first_token_ms, previous?.average_first_token_ms)} lowerIsBetter t={t} />
        <MetricCard icon={<Activity size={17} />} label={t('metrics.successRate')} value={current?.success_rate === null || current?.success_rate === undefined ? '—' : `${current.success_rate.toFixed(1)}%`} change={delta(current?.success_rate, previous?.success_rate)} t={t} />
      </section>

      <div className="dashboard-main-grid">
        {overview ? <PerformanceChart daily={overview.daily} mode={chartMode} onMode={setChartMode} t={t} /> : (
          <section className="dashboard-panel dashboard-chart-panel"><p className="dashboard-empty">{refreshing ? t('loading') : t('trend.empty')}</p></section>
        )}
        <aside className="dashboard-panel dashboard-actions-panel">
          <div className="dashboard-panel-heading"><div><span className="dashboard-kicker">{t('actions.kicker')}</span><h2>{t('actions.title')}</h2></div></div>
          <div className="dashboard-action-list">
            {canEdit && <button disabled={createLoading || !filters} onClick={() => void openCreate()} type="button"><span className="dashboard-action-icon agent"><Bot size={16} /></span><span><strong>{t('actions.create')}</strong><small>{t('actions.createHint')}</small></span><ArrowRight size={15} /></button>}
            {tenant?.permissions.includes('knowledge:view') && tenant.permissions.includes('knowledge:edit') && <Link to="/knowledge/new"><span className="dashboard-action-icon knowledge"><FileText size={16} /></span><span><strong>{t('actions.knowledge')}</strong><small>{t('actions.knowledgeHint')}</small></span><ArrowRight size={15} /></Link>}
            {tenant?.permissions.includes('channels:view') && tenant.permissions.includes('channels:edit') && <Link to="/channels"><span className="dashboard-action-icon channel"><Activity size={16} /></span><span><strong>{t('actions.channel')}</strong><small>{t('actions.channelHint')}</small></span><ArrowRight size={15} /></Link>}
            {tenant?.permissions.includes('evaluations:view') && tenant.permissions.includes('evaluations:edit') && <Link to="/evaluations"><span className="dashboard-action-icon report"><ChartColumnIncreasing size={16} /></span><span><strong>{t('actions.evaluation')}</strong><small>{t('actions.evaluationHint')}</small></span><ArrowRight size={15} /></Link>}
            <Link to={reportHref}><span className="dashboard-action-icon report"><Download size={16} /></span><span><strong>{t('actions.report')}</strong><small>{t('actions.reportHint')}</small></span><ArrowRight size={15} /></Link>
          </div>
        </aside>
      </div>

      <div className="dashboard-lower-grid">
        {overview ? <AssistantTable assistants={overview.top_assistants} locale={locale} t={t} /> : (
          <section className="dashboard-panel dashboard-top-panel"><div className="dashboard-panel-heading"><div><span className="dashboard-kicker">{t('top.kicker')}</span><h2>{t('top.title')}</h2></div></div><p className="dashboard-empty">{refreshing ? t('loading') : t('top.empty')}</p></section>
        )}
        <section className="dashboard-panel dashboard-activity-panel">
          <div className="dashboard-panel-heading"><div><span className="dashboard-kicker">{t('activity.kicker')}</span><h2>{t('activity.title')}</h2></div>{tenant?.permissions.includes('audit:view') && <Link className="dashboard-text-link" to="/audit">{t('activity.all')} <ArrowRight size={14} /></Link>}</div>
          {!overview?.recent_activity.length ? <p className="dashboard-empty">{refreshing ? t('loading') : t('activity.empty')}</p> : (
            <div className="dashboard-activity-list">
              {overview.recent_activity.map((event) => (
                <div className="dashboard-activity-row" key={event.id}>
                  <span className="dashboard-activity-mark"><i /></span>
                  <span><strong>{event.description}</strong><small>{event.actor_name}</small></span>
                  <time>{formatRelativeTime(event.created_at)}</time>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
      <footer className="dashboard-footer"><span>{t('report.historicalNote')}</span><Link to={reportHref}>{t('footerReport')} <ArrowRight size={13} /></Link></footer>
      {createOpen && tenant && <AssistantCreateDialog
        onClose={() => setCreateOpen(false)}
        onCreated={(created) => navigate(`/assistants/${created.id}`)}
        organizations={filters?.organizations ?? []}
        quota={quota}
        tenant={tenant}
      />}
    </section>
  )
}
