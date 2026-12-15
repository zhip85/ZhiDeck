import type { TFunction } from 'i18next'

export function tenantQuotaLabel(t: TFunction<'platform'>, key: string) {
  if (key === 'seats') return t('tenantCompletion.consoleSeats')
  return t(`plans.quotaNames.${key}`, { defaultValue: t('tenantBilling.unknownQuota') })
}

export function formatTenantEntitlement(t: TFunction<'platform'>, key: string, value: unknown, number: Intl.NumberFormat) {
  if (value == null) return { label: '—', tone: '' }
  if (typeof value === 'boolean') {
    return { label: t(value ? 'tenantBilling.included' : 'tenantBilling.excluded'), tone: value ? 'good' : 'neutral' }
  }
  if (typeof value === 'number') return { label: number.format(value), tone: '' }
  const fallback = t('tenantBilling.unknownValue')
  if (typeof value !== 'string') return { label: fallback, tone: '' }
  const prefix = key === 'portal_mode' ? 'plans.portalModes'
    : key === 'portal_overage' ? 'plans.portalOverages'
      : `tenantBilling.entitlementValues.${key}`
  return { label: t(`${prefix}.${value}`, { defaultValue: fallback }), tone: '' }
}

// The existing 409 response lists quota keys and numeric counts in its detail string.
export function formatTenantOverages(t: TFunction<'platform'>, detail: string, number: Intl.NumberFormat) {
  const entries = Array.from(detail.matchAll(/([a-z_]+): (\d+(?:\.\d+)?) > (\d+(?:\.\d+)?)/g), ([, key, used, limit]) =>
    t('tenantBilling.overageItem', {
      item: tenantQuotaLabel(t, key),
      used: number.format(Number(used)),
      limit: number.format(Number(limit)),
    }),
  )
  return [t('tenantBilling.overageHint'), ...(entries.length ? entries : [detail])].join('\n')
}
