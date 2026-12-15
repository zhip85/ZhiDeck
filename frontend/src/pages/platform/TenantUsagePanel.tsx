import { useTranslation } from 'react-i18next'
import { currentLocale } from '../../i18n'

export function TenantUsagePanel({ usage, portalAssigned }: {
  usage: {
    points_used: number
    points_quota: number | null
    seats_used: number
    seats_limit: number | null
    month: string
    portal: { mode: string; seats: number | null }
  }
  portalAssigned: number
}) {
  const { t } = useTranslation('platform')
  const locale = currentLocale()
  const number = new Intl.NumberFormat(locale)
  const percent = new Intl.NumberFormat(locale, { style: 'percent', maximumFractionDigits: 1 })
  const month = new Intl.DateTimeFormat(locale, { year: 'numeric', month: 'long', timeZone: 'UTC' })
    .format(new Date(`${usage.month}-01T00:00:00Z`))
  const rows = [
    { label: t('plans.quotaNames.monthly_points'), used: usage.points_used, limit: usage.points_quota },
    { label: t('tenantCompletion.consoleSeats'), used: usage.seats_used, limit: usage.seats_limit },
    {
      label: t('tenantBilling.assignedPortalSeats'),
      note: t(`plans.portalModes.${usage.portal.mode}`, { defaultValue: t('tenantBilling.unknownValue') }),
      used: portalAssigned,
      limit: usage.portal.seats,
      // Assignment count has no active-user quota semantics in monthly-active mode.
      assignmentOnly: usage.portal.mode !== 'named' && usage.portal.mode !== 'unlimited',
    },
  ] as const
  return (
    <div className="tenant-billing-stack">
      <section className="panel tenant-billing-panel" aria-labelledby="tenant-usage-title">
        <header className="tenant-billing-heading">
          <h2 id="tenant-usage-title">{t('tenantBilling.usageTitle')}</h2>
          <span className="tenant-billing-muted">{month}</span>
        </header>
        <div className="tenant-billing-grid">
          {rows.map(({ label, used, limit, ...details }) => {
            const assignmentOnly = 'assignmentOnly' in details && details.assignmentOnly
            const status = assignmentOnly ? 'assignmentOnly' : limit === null ? 'unlimited'
              : used > limit ? 'exceeded' : used === limit ? 'atLimit' : 'available'
            const tone = status === 'exceeded' ? 'bad' : status === 'atLimit' ? 'warn'
              : status === 'available' ? 'good' : 'neutral'
            const ratio = !assignmentOnly && limit !== null && limit > 0 ? used / limit : null
            return (
              <section className="detail-card tenant-usage-card" key={label}>
                <div className="tenant-billing-heading">
                  <h3>{label}</h3>
                  <span className="tenant-billing-badge" data-tone={tone}>{t(`tenantBilling.${status}`)}</span>
                </div>
                {'note' in details && <p className="tenant-billing-muted">{details.note}</p>}
                <p className="tenant-usage-amount">
                  <strong>{number.format(used)}</strong>
                  {!assignmentOnly && <span> / {limit === null ? t('tenantCompletion.unlimited') : number.format(limit)}</span>}
                </p>
                {assignmentOnly && limit !== null && <p className="tenant-billing-muted">
                  {t('tenantBilling.activeSeatLimit', { limit: number.format(limit) })}
                </p>}
                {ratio !== null && (
                  <div className="tenant-usage-meter">
                    <progress aria-label={t('tenantBilling.quotaUtilization', { item: label })} value={Math.min(ratio, 1)} max={1} data-tone={tone} />
                    <span>{percent.format(ratio)}</span>
                  </div>
                )}
              </section>
            )
          })}
        </div>
      </section>
      <section className="panel tenant-billing-panel" aria-labelledby="tenant-billing-title">
        <header className="tenant-billing-heading">
          <h2 id="tenant-billing-title">{t('tenantBilling.invoices')}</h2>
          <span className="tenant-billing-badge" data-tone="neutral">{t('tenantBilling.billingUnavailable')}</span>
        </header>
        <p className="tenant-billing-muted">{t('tenantBilling.billingHint')}</p>
      </section>
    </div>
  )
}
