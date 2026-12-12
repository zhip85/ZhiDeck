import { useTranslation } from 'react-i18next'
import { useEffect, useState } from 'react'
import { Link, useSearchParams, useLocation } from 'react-router-dom'
import { apiRequest } from '../../api'
import type { PlatformTenant } from '../../types'
import { enumLabel } from '../../i18n'
import { formatDateTime } from '../../i18n/format'
import { TenantIdentityPanel } from './TenantIdentityPanel'
import { PlatformToAMountPanel } from '../app-management/PlatformToAMountPanel'
import { DeviceLicensePanel } from '../workbench/DeviceLicensePanel'
import { WorkbenchPolicyPanel } from '../workbench/WorkbenchPolicyPanel'
import { AuditMetadataCells, type AuditMetadata } from '../audit/AuditMetadataCells'
import { TenantSubscriptionPanel } from './TenantSubscriptionPanel'
type Overview = {
  customer_success_name: string | null
  visited_statuses: string[]
  tenant: PlatformTenant
  profile: {
    code: string
    opening: string
    company_size: string
    country: string
    admin_phone: string
    contract_start: string | null
    contract_end: string | null
  }
  usage: {
    points_used: number
    points_quota: number | null
    seats_used: number
    seats_limit: number | null
    month: string
    portal: {
      mode: string
      seats: number | null
    }
  }
  health: {
    portal_assigned: number
    renewal_risk: string
    days_to_expiry: number | null
    error_rate_7d: number | null
    finished_runs_7d: number
  }
}
export function TenantDetailPage({ tenantId }: { tenantId: string }) {
  const { t } = useTranslation(['platform', 'nav'])
  const [overview, setOverview] = useState<Overview | null>(null)
  const [params, setParams] = useSearchParams()
  const requestedTab = params.get('tab') ?? 'overview'
  const tab = ['overview', 'subscription', 'usage', 'contacts', 'workbench', 'app-management', 'operations'].includes(requestedTab)
    ? requestedTab
    : 'overview'
  const location = useLocation()
  const [revision, setRevision] = useState(0)
  const [action, setAction] = useState('')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<string>(location.state?.notice ?? '')
  const [error, setError] = useState('')
  const [operations, setOperations] = useState<AuditMetadata[]>([])
  const [total, setTotal] = useState(0)
  const [offset, setOffset] = useState(0)
  useEffect(() => {
    let active = true
    apiRequest<Overview>(`/api/v1/platform/tenants/${tenantId}/overview`)
      .then((result) => {
        if (active) setOverview(result)
      })
      .catch((err: Error) => {
        if (active) setError(err.message)
      })
    return () => {
      active = false
    }
  }, [tenantId, revision])
  useEffect(() => {
    if (tab !== 'operations') return
    let active = true
    apiRequest<{
      items: AuditMetadata[]
      total: number
    }>(`/api/v1/platform/tenants/${tenantId}/operation-history?limit=20&offset=${offset}`)
      .then((result) => {
        if (active) {
          setOperations(result.items)
          setTotal(result.total)
        }
      })
      .catch((err: Error) => {
        if (active) setError(err.message)
      })
    return () => {
      active = false
    }
  }, [tenantId, tab, offset, revision])
  const tenant = overview?.tenant
  return (
    <section className="platform-tenants-page">
      <Link to="/platform/tenants">{t('tenantCompletion.backToTenants')}</Link>
      {error && (
        <p className="members-error" role="alert">
          {error}
        </p>
      )}
      {notice && <p role="status">{notice}</p>}
      {!overview && !error && <p>{t('tenantCompletion.loadingTenantDetails')}</p>}
      {overview && tenant && (
        <>
          <header className="platform-page-heading">
            <div>
              <h1>{tenant.name}</h1>
              <p>
                {overview.profile.code} · {enumLabel('plan', tenant.plan)} · {enumLabel('region', tenant.region)}
              </p>
              <p>{enumLabel('tenantStatus', tenant.status)}</p>
            </div>
            <Link className="secondary-button" to={`/platform/tenants/${tenantId}/edit`}>
              {t('tenantCompletion.editTenant136')}
            </Link>
          </header>
          <p>https://{tenant.slug}.beework.ai</p>
          <ol className="tenant-lifecycle-bar" aria-label={t('tenantCompletion.tenantLifecycle')}>
            {['trial', 'active', 'grace', 'read_only', 'suspended', 'pending_deletion', 'deleted'].map((status) => (
              <li key={status} aria-current={status === tenant.status ? 'step' : undefined}>
                {status !== tenant.status && overview.visited_statuses.includes(status) ? '✓ ' : ''}
                {enumLabel('tenantStatus', status)}
              </li>
            ))}
          </ol>
          {!!tenant.available_actions.length && (
            <form
              className="panel"
              onSubmit={async (event) => {
                event.preventDefault()
                if (!action) return
                setBusy(true)
                setError('')
                try {
                  const result = await apiRequest<{
                    operation: unknown
                  }>(`/api/v1/platform/tenants/${tenantId}/lifecycle`, {
                    method: 'POST',
                    body: JSON.stringify({ action, reason }),
                  })
                  setNotice(
                    result.operation
                      ? t('tenantCompletion.submittedForReviewByAnotherPlatformAdministrator')
                      : t('tenantCompletion.lifecycleActionCompleted'),
                  )
                  setAction('')
                  setReason('')
                  setRevision((value) => value + 1)
                } catch (err) {
                  setError(err instanceof Error ? err.message : t('tenantCompletion.actionFailed'))
                } finally {
                  setBusy(false)
                }
              }}
            >
              <label>
                {t('tenantCompletion.lifecycleAction')}
                <select required value={action} onChange={(event) => setAction(event.target.value)}>
                  <option value="">{t('tenantCompletion.chooseAnAction')}</option>
                  {tenant.available_actions.map((item) => (
                    <option key={item.action} value={item.action}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </label>
              {action && (
                <>
                  <p>
                    {t('tenantCompletion.newStatus')}
                    {enumLabel(
                      'tenantStatus',
                      tenant.available_actions.find((item) => item.action === action)?.to_status ?? tenant.status,
                    )}
                    {t('tenantCompletion.theActionIsAuditedOnBothSides')}
                  </p>
                  <label>
                    {t('tenantCompletion.reason')}
                    <textarea
                      maxLength={500}
                      required={tenant.available_actions.find((item) => item.action === action)?.requires_review}
                      value={reason}
                      onChange={(event) => setReason(event.target.value)}
                    />
                  </label>
                  <button disabled={busy} type="submit">
                    {t('tenantCompletion.confirmAction')}
                  </button>
                </>
              )}
            </form>
          )}
          <nav className="platform-tenant-detail-tabs" aria-label={t('tenantCompletion.tenantDetailTabs')}>
            {[
              ['overview', t('tenantCompletion.overview')],
              ['subscription', t('tenantCompletion.subscriptionAndEntitlements')],
              ['usage', t('tenantCompletion.usageAndBilling')],
              ['contacts', t('tenantCompletion.administratorsAndContacts')],
              ['workbench', t('workbench.title')],
              ['app-management', t('nav:appManagement')],
              ['operations', t('tenantCompletion.operationHistory')],
            ].map(([value, label]) => (
              <button
                key={value}
                type="button"
                className={tab === value ? 'secondary-button' : 'text-button'}
                aria-current={tab === value ? 'page' : undefined}
                onClick={() => {
                  setError('')
                  setParams({ tab: value })
                  setRevision((current) => current + 1)
                }}
              >
                {label}
              </button>
            ))}
          </nav>
          {tab === 'overview' && (
            <section className="panel">
              <h2>{t('tenantCompletion.tenantInformation')}</h2>
              <div className="tenant-detail-groups">
                <section>
                  <h3>{t('tenantCompletion.company')}</h3>
                  <p>
                    {overview.profile.code} · {overview.profile.opening}
                  </p>
                  <p>
                    {overview.profile.country || '—'} · {overview.profile.company_size || '—'} · {tenant.industry}
                  </p>
                  <p>
                    {t('tenantCompletion.customerSuccess')}
                    {overview.customer_success_name || t('tenantCompletion.unassigned')}
                  </p>
                  <Link to={`/platform/tenants/${tenantId}/edit?section=company`}>
                    {t('tenantCompletion.editCompanyInformation')}
                  </Link>
                </section>
                <section>
                  <h3>{t('tenantCompletion.tenantAdministrators')}</h3>
                  <p>
                    {tenant.admin_name || t('tenantCompletion.awaitingInvitationAcceptance')} ·{' '}
                    {tenant.admin_email || tenant.admin_invitation_email}
                  </p>
                  <p>{overview.profile.admin_phone || t('tenantCompletion.noPhoneProvided')}</p>
                  <Link to={`?tab=contacts`}>{t('tenantCompletion.administratorsAndContacts158')}</Link>
                </section>
                <section>
                  <h3>{t('tenantCompletion.planAndTerm')}</h3>
                  <p>
                    {enumLabel('plan', tenant.plan)} · {overview.usage.seats_limit ?? t('tenantCompletion.unlimited')}
                    {t('tenantCompletion.consoleSeats159')}
                  </p>
                  <p>
                    {overview.profile.contract_start || '—'}
                    {t('tenantCompletion.to')}
                    {(tenant.status === 'trial'
                      ? tenant.trial_ends_at?.slice(0, 10)
                      : overview.profile.contract_end || tenant.trial_ends_at?.slice(0, 10)) || '—'}
                  </p>
                  <Link to="?tab=subscription">{t('tenantCompletion.manageSubscriptionAndEntitlements')}</Link>
                </section>
                <section>
                  <h3>{t('tenantCompletion.deployment')}</h3>
                  <p>
                    {enumLabel('region', tenant.region)}
                    {t('tenantCompletion.sharedIsolation')}
                    {tenant.timezone}
                  </p>
                  <p>https://{tenant.slug}.beework.ai</p>
                  <p>{t('tenantCompletion.industryPackNone')}</p>
                  <Link to={`/platform/tenants/${tenantId}/edit?section=deployment`}>
                    {t('tenantCompletion.editDeployment')}
                  </Link>
                </section>
              </div>
              <h2>{t('tenantCompletion.health')}</h2>
              <p>
                {t('tenantCompletion.points')}
                {overview.usage.points_used} / {overview.usage.points_quota ?? t('tenantCompletion.unlimited')}
              </p>
              <p>
                {t('tenantCompletion.consoleSeats167')}
                {overview.usage.seats_used} / {overview.usage.seats_limit ?? t('tenantCompletion.unlimited')}
              </p>
              <p>
                {t('tenantCompletion.portalSeats168')}
                {overview.usage.portal.mode} · {overview.health.portal_assigned} /{' '}
                {overview.usage.portal.seats ?? t('tenantCompletion.unlimited')}
              </p>
              <p>
                {t('tenantCompletion.errorRateOverTheLast7Days')}
                {overview.health.error_rate_7d === null
                  ? t('tenantCompletion.noCompletedRunsYet')
                  : `${(overview.health.error_rate_7d * 100).toFixed(1)}%`}
              </p>
              <p>
                {t('tenantCompletion.renewalRisk')}
                {
                  {
                    high: t('tenantCompletion.high'),
                    medium: t('tenantCompletion.medium'),
                    low: t('tenantCompletion.low'),
                    unknown: t('tenantCompletion.noExpiryDate'),
                  }[overview.health.renewal_risk]
                }
                {t('tenantCompletion.mediumWithin30DaysHighWithin7DaysBillingIsNotConnectedYet')}
              </p>
              <Link to="?tab=usage">{t('tenantCompletion.usageAndBilling177')}</Link>
            </section>
          )}
          {tab === 'subscription' && (
            <TenantSubscriptionPanel tenantId={tenantId} onSaved={() => setRevision((value) => value + 1)} />
          )}
          {tab === 'usage' && (
            <section className="panel">
              <h2>
                {overview.usage.month}
                {t('tenantCompletion.usage')}
              </h2>
              <p>
                {t('tenantCompletion.points179')}
                {overview.usage.points_used} / {overview.usage.points_quota ?? t('tenantCompletion.unlimited')}
              </p>
              <p>{t('tenantCompletion.billingIsNotAvailableYetNoBillingDataIsShown')}</p>
            </section>
          )}
          {tab === 'contacts' && <TenantIdentityPanel tenantId={tenantId} />}
          {tab === 'workbench' && <div className="settings-page">
            <DeviceLicensePanel key={tenantId} tenantId={tenantId} platform editable={tenant.status !== 'deleted'} />
            <WorkbenchPolicyPanel key={`policy-${tenantId}`} tenantId={tenantId} platform editable={tenant.status !== 'deleted'} />
          </div>}
          {tab === 'app-management' && <PlatformToAMountPanel key={tenantId} tenantId={tenantId}
            canEnable={['trial', 'active', 'grace'].includes(tenant.status)} />}
          {tab === 'operations' && (
            <section className="panel">
              <h2>{t('tenantCompletion.operationHistory')}</h2>
              <div className="table-wrap">
                <table className="members-table">
                  <thead><tr>
                    <th>{t('workbench.audit.action')}</th><th>{t('workbench.audit.actor')}</th>
                    <th>{t('tenantCompletion.time')}</th><th>{t('workbench.audit.category')}</th><th>{t('workbench.audit.result')}</th>
                  </tr></thead>
                  <tbody>{operations.map((row) => <tr key={row.id}>
                    <AuditMetadataCells entry={row} />
                    <td>{formatDateTime(row.created_at, tenant.timezone)}</td>
                    <td>{t(`workbench.audit.categories.${row.category}`, { defaultValue: row.category })}</td>
                    <td>{t(`workbench.audit.results.${row.result}`, { defaultValue: row.result })}</td>
                  </tr>)}</tbody>
                </table>
              </div>
              <button disabled={offset === 0} onClick={() => setOffset((value) => Math.max(0, value - 20))}>
                {t('tenantCompletion.previousPage')}
              </button>
              <button disabled={offset + 20 >= total} onClick={() => setOffset((value) => value + 20)}>
                {t('tenantCompletion.nextPage')}
              </button>
            </section>
          )}
        </>
      )}
    </section>
  )
}
