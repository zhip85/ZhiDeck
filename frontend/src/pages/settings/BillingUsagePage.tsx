import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'

type BillingUsage = { month: string; plan_name: string; points_used: number; points_quota: number | null; seats_used: number; seats_limit: number | null }

export function BillingUsagePage({ tenantId }: { tenantId: string }) {
  const { t } = useTranslation('platform')
  const [usage, setUsage] = useState<BillingUsage | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    apiRequest<BillingUsage>('/api/v1/tenant/billing/usage', {}, tenantId)
      .then((result) => { if (active) setUsage(result) })
      .catch((err: Error) => { if (active) setError(err.message) })
    return () => { active = false }
  }, [tenantId])
  return <section className="panel">
    <h1>{t('billingUsage.title')}</h1>
    {error && <p className="members-error" role="alert">{error}</p>}
    {!usage && !error && <p>{t('tenantIdentity.loading')}</p>}
    {usage && <dl>
      <dt>{t('billingUsage.month')}</dt><dd>{usage.month}</dd>
      <dt>{t('billingUsage.plan')}</dt><dd>{usage.plan_name}</dd>
      <dt>{t('billingUsage.points')}</dt><dd>{usage.points_used.toLocaleString()} / {usage.points_quota?.toLocaleString() ?? '∞'}</dd>
      <dt>{t('billingUsage.seats')}</dt><dd>{usage.seats_used} / {usage.seats_limit ?? '∞'}</dd>
    </dl>}
  </section>
}
