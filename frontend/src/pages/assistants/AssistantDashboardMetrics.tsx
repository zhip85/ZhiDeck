import { useEffect, useState } from 'react'
import { Activity, ChartColumnIncreasing, Clock3, Sparkles } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { EnvironmentFilter } from '../../components/EnvironmentFilter'
import { apiRequest } from '../../api'
import type { TenantEnvironmentName } from '../../types'
import { delta, localDateInTimezone } from '../dashboard/dateUtils'
import type { AssistantDashboard, DashboardDay } from '../dashboard/types'

function formatted(value: number | null | undefined, locale: string) {
  return value === null || value === undefined ? '—' : value.toLocaleString(locale, { maximumFractionDigits: 1 })
}

function formattedDecimal(value: string | null | undefined, locale: string) {
  if (value === null || value === undefined) return '—'
  const amount = Number(value)
  return Number.isFinite(amount) ? amount.toLocaleString(locale, { maximumFractionDigits: 2 }) : '—'
}

function MonthComparison({ current, previous, lowerIsBetter, locale, label }: {
  current: number | null | undefined
  previous: number | null | undefined
  lowerIsBetter?: boolean
  locale: string
  label: string
}) {
  const change = delta(current, previous)
  const favorable = change !== null && (lowerIsBetter ? change < 0 : change > 0)
  const unfavorable = change !== null && (lowerIsBetter ? change > 0 : change < 0)
  const formattedChange = change === null ? '—' : `${change > 0 ? '+' : ''}${change.toLocaleString(locale, { maximumFractionDigits: 1 })}%`
  return <small className="assistant-month-comparison"><span className={`dashboard-delta ${favorable ? 'positive' : unfavorable ? 'negative' : 'neutral'}`}>{formattedChange}</span> {label}</small>
}

function AssistantTrend({ daily, t }: { daily: DashboardDay[]; t: (key: string) => string }) {
  const peak = Math.max(1, ...daily.map((day) => day.conversations))
  const hasData = daily.some((day) => day.conversations > 0)
  const resolutionPoints = daily
    .map((day, index) => day.ended ? `${daily.length < 2 ? 50 : index / (daily.length - 1) * 100},${100 - day.resolved / day.ended * 100}` : null)
    .filter((point): point is string => point !== null)
    .join(' ')
  return (
    <>
      <div className="assistant-metric-trend">
        {hasData ? <>
          {daily.map((day) => (
            <span key={day.day} title={`${day.day}: ${day.conversations}`}>
              <i style={{ height: `${Math.max(day.conversations ? 5 : 0, day.conversations / peak * 100)}%` }} />
            </span>
          ))}
          <svg aria-label={t('assistant.resolutionTrend')} role="img" preserveAspectRatio="none" viewBox="0 0 100 100">
            {resolutionPoints && <polyline points={resolutionPoints} />}
          </svg>
        </> : <p>{t('assistant.noTrend')}</p>}
      </div>
      {hasData && <div className="assistant-trend-legend">
        <span><i className="legend-bar" />{t('trend.conversations')}</span>
        <span><i className="legend-line" />{t('trend.resolution')}</span>
      </div>}
    </>
  )
}

export function AssistantDashboardMetrics({ assistantId, environments, tenantId }: { assistantId: string; environments: TenantEnvironmentName[]; tenantId: string }) {
  const { t, i18n } = useTranslation('dashboard')
  const [environment, setEnvironment] = useState<TenantEnvironmentName>('production')
  const [retryTick, setRetryTick] = useState(0)
  const [data, setData] = useState<AssistantDashboard | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    apiRequest<AssistantDashboard>(`/api/v1/dashboard/assistants/${assistantId}?environment=${environment}`, {}, tenantId, true)
      .then((result) => { if (active) { setData(result); setError('') } })
      .catch((requestError: Error) => { if (active) setError(requestError.message || t('loadFailed')) })
    return () => { active = false }
  }, [assistantId, environment, retryTick, tenantId, t])

  function changeEnvironment(value: TenantEnvironmentName) {
    setData(null)
    setError('')
    setEnvironment(value)
  }

  return (
    <section className="assistant-metrics-panel">
      <header className="assistant-metrics-heading">
        <div><span className="dashboard-kicker">{t('assistant.kicker')}</span><h2>{t('assistant.title')}</h2></div>
        <EnvironmentFilter environments={environments} onChange={changeEnvironment} value={environment} />
      </header>
      {error ? (
        <p className="form-error" role="alert">{error} <button className="text-button" onClick={() => { setError(''); setRetryTick(retryTick + 1) }} type="button">{t('retry')}</button></p>
      ) : data ? (
        <Metrics data={data} environment={environment} assistantId={assistantId} t={t} locale={i18n.language} />
      ) : <p className="wizard-muted" role="status">{t('loading')}</p>}
    </section>
  )
}

function Metrics({ data, environment, assistantId, t, locale }: {
  data: AssistantDashboard
  environment: TenantEnvironmentName
  assistantId: string
  t: (key: string) => string
  locale: string
}) {
  const month = data.month
  const previous = data.previous_month
  const endDate = localDateInTimezone(data.timezone)
  const reportQuery = new URLSearchParams({
    start_date: `${endDate.slice(0, 7)}-01`,
    end_date: endDate,
    assistant_id: assistantId,
    environment,
  })

  return (
    <>
      <div className="assistant-metrics-grid">
        <article><span><Activity size={15} />{t('metrics.totalCalls')}</span><strong>{formatted(month.call_count, locale)}</strong><MonthComparison current={month.call_count} previous={previous?.call_count} locale={locale} label={t('assistant.previousMonth')} /></article>
        <article><span><ChartColumnIncreasing size={15} />{t('metrics.successRate')}</span><strong>{month.success_rate == null ? '—' : `${month.success_rate.toFixed(1)}%`}</strong><MonthComparison current={month.success_rate} previous={previous?.success_rate} locale={locale} label={t('assistant.previousMonth')} /></article>
        <article><span><Clock3 size={15} />{t('metrics.responseTime')}</span><strong>{month.average_response_ms == null ? '—' : `${Math.round(month.average_response_ms)} ms`}</strong><MonthComparison current={month.average_response_ms} previous={previous?.average_response_ms} lowerIsBetter locale={locale} label={t('assistant.previousMonth')} /></article>
        <article><span><Sparkles size={15} />{t('metrics.pointsPerCall')}</span><strong>{formattedDecimal(month.points_per_call, locale)}</strong><MonthComparison current={month.points_per_call == null ? null : Number(month.points_per_call)} previous={previous?.points_per_call == null ? null : Number(previous.points_per_call)} lowerIsBetter locale={locale} label={t('assistant.previousMonth')} /></article>
      </div>
      <div className="assistant-trend-heading"><strong>{t('assistant.trend')}</strong><span>{t('assistant.last14')}</span></div>
      <AssistantTrend daily={data.trend} t={t} />
      <Link className="dashboard-text-link" to={`/reports/assistant-performance?${reportQuery.toString()}`}>{t('assistant.report')}</Link>
    </>
  )
}
