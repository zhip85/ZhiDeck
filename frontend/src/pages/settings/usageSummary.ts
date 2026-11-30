import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'

export type Budget = {
  monthly_points: number
  thresholds: number[]
  recipients: string[]
  pause_non_production: boolean
  percent_used: number
  paused: boolean
}

export type UsageSummary = {
  month: string
  points_used: number
  points_quota: number | null
  projected_points: number
  seats_used: number
  seats_limit: number | null
  environment_count: number
  plan_name: string
  billing_cycle: 'monthly' | 'yearly'
  renews_at: string | null
  budget: Budget
  history: { month: string; points: number }[]
  by_assistant: { assistant_id: string | null; name: string | null; points: number; share: number; other: boolean }[]
  synced_at: string | null
  sync_error: string | null
}

/**
 * Load the subscription usage summary. ``endpoint`` decides which permission the server checks: ``settings:view`` for
 * the settings tab, ``billing:view`` for the billing-only page (a billing administrator has no settings access).
 */
export function useUsageSummary(
  tenantId: string,
  endpoint = '/api/v1/tenant/usage',
  onLoad?: (summary: UsageSummary) => void,
) {
  const { t } = useTranslation('settings')
  const [summary, setSummary] = useState<UsageSummary | null>(null)
  const [error, setError] = useState('')
  const load = useCallback(() => {
    let active = true
    apiRequest<UsageSummary>(endpoint, {}, tenantId)
      .then((result) => { if (active) { setSummary(result); setError(''); onLoad?.(result) } })
      .catch((requestError: Error) => { if (active) setError(requestError.message || t('usage.loadFailed')) })
    return () => { active = false }
  }, [tenantId, endpoint, onLoad, t])
  useEffect(() => load(), [load])
  return { summary, error, setError, reload: load }
}
