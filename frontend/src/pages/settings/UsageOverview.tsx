import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { formatDateTime } from '../../i18n/format'
import type { UsageSummary } from './usageSummary'

/** Plan, points, trend and per-assistant split: the read-only half shared by the settings tab and the billing page. */
export function UsageOverview({ summary }: { summary: UsageSummary }) {
  const { t, i18n } = useTranslation('settings')
  const number = useCallback((value: number) => value.toLocaleString(i18n.language), [i18n.language])
  const peak = Math.max(1, summary.budget.monthly_points, ...summary.history.map((item) => item.points))
  const quotaPercent = summary.points_quota ? Math.min(100, (summary.points_used / summary.points_quota) * 100) : 0

  return (
    <>
      <div className="detail-card usage-plan">
        <div>
          <h2>{t('usage.currentPlan')}</h2>
          <strong className="usage-plan-name">{summary.plan_name} · {t(`usage.cycle.${summary.billing_cycle}`)}</strong>
          <small>
            {summary.renews_at ? t('usage.renews', { date: formatDateTime(summary.renews_at) }) : t('usage.noRenewal')}
            {' · '}{t('usage.seatsCount', { count: summary.seats_limit ?? 0 })}
            {' · '}{t('usage.environmentsCount', { count: summary.environment_count })}
          </small>
        </div>
        <p className="usage-plan-note">{t('usage.changePlanNote')}</p>
      </div>

      <div className="usage-tiles">
        <div className="detail-card usage-tile">
          <small>{t('usage.pointsUsed')}</small>
          <strong>{number(summary.points_used)}{summary.points_quota !== null && <span> / {number(summary.points_quota)}</span>}</strong>
          {summary.points_quota !== null && (
            <div aria-label={t('usage.pointsUsed')} aria-valuemax={100} aria-valuemin={0} aria-valuenow={Math.round(quotaPercent)} className="usage-meter" role="progressbar"><i style={{ width: `${quotaPercent}%` }} /></div>
          )}
          {summary.points_quota === null && <small>{t('usage.unlimited')}</small>}
        </div>
        <div className="detail-card usage-tile">
          <small>{t('usage.seats')}</small>
          <strong>{summary.seats_used}{summary.seats_limit !== null && <span> / {summary.seats_limit}</span>}</strong>
        </div>
        <div className="detail-card usage-tile">
          <small>{t('usage.projected')}</small>
          <strong>{number(summary.projected_points)}</strong>
          <small>{t('usage.projectedHint')}</small>
        </div>
      </div>
      <p className="usage-sync">
        {summary.synced_at ? t('usage.syncedAt', { time: formatDateTime(summary.synced_at) }) : t('usage.neverSynced')}
        {summary.sync_error && <span className="form-error"> · {t('usage.syncError')}</span>}
      </p>

      <div className="detail-card">
        <h2>{t('usage.trend')}</h2>
        <p className="usage-hint">{t('usage.trendHint')}</p>
        <div className="usage-chart" role="img" aria-label={t('usage.trend')}>
          <div className="usage-budget-line" style={{ bottom: `${(summary.budget.monthly_points / peak) * 100}%` }}><span>{t('usage.budgetLine', { value: number(summary.budget.monthly_points) })}</span></div>
          {summary.history.map((item) => (
            <div className="usage-bar-col" key={item.month}>
              <span className="usage-bar-value">{number(item.points)}</span>
              <i className={`usage-bar${item.points > summary.budget.monthly_points ? ' over' : ''}`} style={{ height: `${Math.max(2, (item.points / peak) * 100)}%` }} />
              <small>{item.month}</small>
            </div>
          ))}
        </div>
      </div>

      <div className="detail-card">
        <h2>{t('usage.byAssistant')}</h2>
        {summary.by_assistant.length === 0 && <p className="usage-hint">{t('usage.byAssistantEmpty')}</p>}
        {summary.by_assistant.map((item, index) => (
          <div className="usage-row" key={item.assistant_id ?? `x${index}`}>
            <span>{item.other ? t('usage.other') : item.name ?? t('usage.unattributed')}</span>
            <div className="usage-meter"><i style={{ width: `${Math.round(item.share * 100)}%` }} /></div>
            <span>{number(item.points)} <small>({Math.round(item.share * 100)}%)</small></span>
          </div>
        ))}
      </div>
    </>
  )
}
