import { useTranslation } from 'react-i18next'
import { UsageOverview } from './UsageOverview'
import { useUsageSummary } from './usageSummary'

/**
 * Billing-only console page (``billing:view``): a billing administrator has no settings access, so this reads the
 * billing-scoped endpoint and shows the same read-only overview as the settings tab, without the budget form.
 */
export function BillingUsagePage({ tenantId }: { tenantId: string }) {
  const { t } = useTranslation('settings')
  const { summary, error } = useUsageSummary(tenantId, '/api/v1/tenant/billing/usage')
  return (
    <section className="settings-page usage-page">
      <div className="page-heading"><div><h1>{t('usage.billingTitle')}</h1><p>{t('usage.billingSubtitle')}</p></div></div>
      {error && <p className="form-error" role="alert">{error}</p>}
      {!summary && !error && <p>{t('usage.loading')}</p>}
      {summary && (
        <>
          <UsageOverview summary={summary} />
          <p className="usage-hint">{t('usage.billingBudgetHint')}</p>
        </>
      )}
    </section>
  )
}
