import { useTranslation } from 'react-i18next'
import { useEffect, useState } from 'react'
import { Link, useSearchParams, useLocation } from 'react-router-dom'
import { apiRequest } from '../../api'
import type { PlatformTenant } from '../../types'
import { ArrowLeft } from 'lucide-react'
import { currentLocale, enumLabel } from '../../i18n'
import { formatDateTime } from '../../i18n/format'
import { TenantIdentityPanel } from './TenantIdentityPanel'
import { PlatformAppMountPanel } from '../app-management/PlatformAppMountPanel'
import { MARKETPLACE } from '../app-marketplace/routes'
import { DeviceLicensePanel } from '../workbench/DeviceLicensePanel'
import { WorkbenchPolicyPanel } from '../workbench/WorkbenchPolicyPanel'
import { AuditMetadataCells, type AuditMetadata } from '../audit/AuditMetadataCells'
import { TenantSubscriptionPanel } from './TenantSubscriptionPanel'
import { TenantUsagePanel } from './TenantUsagePanel'
import { TenantLifecycleDialog } from './TenantLifecycleDialog'
import './tenant-management.css'
import './tenant-billing.css'

type Industry = { code: string; name_zh: string; name_en: string }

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
  const [retainSubscription, setRetainSubscription] = useState(false)
  const [showLifecycle, setShowLifecycle] = useState(false)
  const [overviewError, setOverviewError] = useState('')
  const [industries, setIndustries] = useState<Industry[]>([])
  const [notice, setNotice] = useState<string>(location.state?.notice ?? '')
  const [error, setError] = useState('')
  const [operations, setOperations] = useState<AuditMetadata[]>([])
  const [total, setTotal] = useState(0)
  const [offset, setOffset] = useState(0)
  useEffect(() => {
    let active = true
    apiRequest<Overview>(`/api/v1/platform/tenants/${tenantId}/overview`)
      .then((result) => {
        if (active) {
          setOverview(result)
          setOverviewError('')
        }
      })
      .catch((err: Error) => {
        if (active) setOverviewError(err.message)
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
  useEffect(() => {
    let active = true
    apiRequest<Industry[]>('/api/v1/platform/industries')
      .then((rows) => { if (active) setIndustries(rows) })
      .catch(() => {})
    return () => { active = false }
  }, [])
  const tenant = overview?.tenant
  const industry = industries.find((item) => item.code === tenant?.industry)
  const canEdit = !!tenant && !['deleted', 'provisioning'].includes(tenant.status)
  const number = new Intl.NumberFormat(currentLocale())
  const percent = new Intl.NumberFormat(currentLocale(), { style: 'percent', maximumFractionDigits: 1 })
  const quota = (used: number, limit: number | null) => `${number.format(used)} / ${limit == null ? t('tenantCompletion.unlimited') : number.format(limit)}`
  const retryOverview = () => {
    setOverviewError('')
    setRevision((value) => value + 1)
  }
  return (
    <section className="platform-tenants-page tenant-detail-page">
      <Link className="back-link" to="/platform/tenants"><ArrowLeft size={14} />{t('tenantCompletion.backToTenants')}</Link>
      {error && (
        <p className="members-error" role="alert">
          {error}
        </p>
      )}
      {notice && <p role="status">{notice}</p>}
      {overviewError && <div className="members-error" role="alert">
        <p>{overviewError}</p>
        <button type="button" className="secondary-button" onClick={retryOverview}>{t('tenantUi.retry')}</button>
      </div>}
      {!overview && !overviewError && <p role="status">{t('tenantCompletion.loadingTenantDetails')}</p>}
      {overview && tenant && (
        <>
          <header className="platform-page-heading">
            <div>
              <h1>{tenant.name}</h1>
              <p>
                {overview.profile.code} · {enumLabel('plan', tenant.plan)} · {enumLabel('modelRegion', tenant.region)}
              </p>
            </div>
            <div className="tenant-status-actions">
              <span className={`member-status ${['trial', 'active', 'grace'].includes(tenant.status) ? 'active' : 'inactive'}`}>
                <i />{enumLabel('tenantStatus', tenant.status)}
              </span>
              {tenant.provisioning_id && <Link className="secondary-button" to={`/platform/tenants/new?provision=${tenant.provisioning_id}`}>{t('provisioning.progress')}</Link>}
              {canEdit && <Link className="secondary-button" to={`/platform/tenants/${tenantId}/edit`}>{t('tenantCompletion.editTenant136')}</Link>}
              {tenant.available_actions.length > 0 && (
                <button type="button" className="secondary-button" onClick={() => setShowLifecycle(true)}>{t('tenantCompletion.lifecycleAction')}</button>
              )}
            </div>
          </header>
          <ol className="tenant-lifecycle-bar" aria-label={t('tenantCompletion.tenantLifecycle')}>
            {['trial', 'active', 'grace', 'read_only', 'suspended', 'pending_deletion', 'deleted'].map((status) => (
              <li key={status} aria-current={status === tenant.status ? 'step' : undefined}>
                {status !== tenant.status && overview.visited_statuses.includes(status) ? '✓ ' : ''}
                {enumLabel('tenantStatus', status)}
              </li>
            ))}
          </ol>
          {showLifecycle && <TenantLifecycleDialog tenant={tenant} onClose={() => setShowLifecycle(false)} onSaved={(result) => {
            setShowLifecycle(false)
            setError('')
            setNotice(t(result.operation ? 'tenantCompletion.submittedForReviewByAnotherPlatformAdministrator' : 'tenantCompletion.lifecycleActionCompleted'))
            setOverview({ ...overview, tenant: result.tenant })
            retryOverview()
          }} />}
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
            <>
              <section className="panel tenant-overview-panel">
                <div className="tenant-overview-heading">
                  <h2>{t('tenantCompletion.health')}</h2>
                  <Link to="?tab=usage">{t('tenantCompletion.usageAndBilling177')}</Link>
                </div>
                <dl className="tenant-metrics">
                  <div><dt>{t('tenantUi.points')}</dt><dd>{quota(overview.usage.points_used, overview.usage.points_quota)}</dd></div>
                  <div><dt>{t('tenantCompletion.consoleSeats')}</dt><dd>{quota(overview.usage.seats_used, overview.usage.seats_limit)}</dd></div>
                  <div>
                    <dt>{t('tenantCompletion.portalSeats')}</dt>
                    <dd>{quota(overview.health.portal_assigned, overview.usage.portal.seats)}</dd>
                    <dd className="tenant-metric-note">{t(`plans.portalModes.${overview.usage.portal.mode}`, { defaultValue: '—' })}</dd>
                  </div>
                  <div>
                    <dt>{t('tenantUi.errorRate')}</dt>
                    <dd>{overview.health.error_rate_7d == null ? '—' : percent.format(overview.health.error_rate_7d)}</dd>
                    {overview.health.error_rate_7d == null && <dd className="tenant-metric-note">{t('tenantCompletion.noCompletedRunsYet')}</dd>}
                  </div>
                  <div>
                    <dt>{t('tenantUi.renewalRisk')}</dt>
                    <dd>{t(`tenantUi.risks.${overview.health.renewal_risk}`, { defaultValue: '—' })}</dd>
                    <dd className="tenant-metric-note">{t('tenantUi.riskThresholds')}</dd>
                  </div>
                </dl>
              </section>
              <section aria-labelledby="tenant-information-title" className="tenant-information">
                <h2 id="tenant-information-title">{t('tenantCompletion.tenantInformation')}</h2>
                <div className="tenant-detail-groups">
                  <section className="detail-card">
                    <h3>{t('tenantCompletion.company')}</h3>
                    <p>{overview.profile.code} · {t(`tenantIdentity.openings.${overview.profile.opening}`, { defaultValue: '—' })}</p>
                    <p>{overview.profile.country || '—'} · {overview.profile.company_size || '—'} · {(currentLocale() === 'zh-CN' ? industry?.name_zh : industry?.name_en) || '—'}</p>
                    <p>{t('tenantCompletion.customerSuccess')}{overview.customer_success_name || t('tenantCompletion.unassigned')}</p>
                    {canEdit && <Link to={`/platform/tenants/${tenantId}/edit?section=company`}>{t('tenantCompletion.editCompanyInformation')}</Link>}
                  </section>
                  <section className="detail-card">
                    <h3>{t('tenantCompletion.tenantAdministrators')}</h3>
                    <p>{tenant.admin_name || tenant.admin_invitation_name || t(tenant.admin_invitation_email ? 'tenantCompletion.awaitingInvitationAcceptance' : 'tenantUi.noAdministrator')}</p>
                    {(tenant.admin_email || tenant.admin_invitation_email) && <p>{tenant.admin_email || tenant.admin_invitation_email}</p>}
                    {overview.profile.admin_phone && <p>{overview.profile.admin_phone}</p>}
                    <Link to="?tab=contacts">{t('tenantCompletion.administratorsAndContacts158')}</Link>
                  </section>
                  <section className="detail-card">
                    <h3>{t('tenantCompletion.planAndTerm')}</h3>
                    <p>{enumLabel('plan', tenant.plan)} · {overview.usage.seats_limit ?? t('tenantCompletion.unlimited')}{t('tenantCompletion.consoleSeats159')}</p>
                    <p>{t('tenantUi.portalGrant', {
                      mode: t(`plans.portalModes.${overview.usage.portal.mode}`, { defaultValue: '—' }),
                      seats: overview.usage.portal.seats ?? t('tenantCompletion.unlimited'),
                    })}</p>
                    <p>{t('tenantCompletion.valueToValue', {
                      v0: overview.profile.contract_start || '—',
                      v1: (tenant.status === 'trial' ? tenant.trial_ends_at?.slice(0, 10) : overview.profile.contract_end || tenant.trial_ends_at?.slice(0, 10)) || '—',
                    })}</p>
                    <Link to="?tab=subscription">{t('tenantCompletion.manageSubscriptionAndEntitlements')}</Link>
                  </section>
                  <section className="detail-card">
                    <h3>{t('tenantCompletion.deployment')}</h3>
                    <p>{enumLabel('modelRegion', tenant.region)}{t('tenantCompletion.sharedIsolation')}{tenant.timezone}</p>
                    <p>{t('tenantUi.workspaceSlug', { slug: tenant.slug })}</p>
                    <p>{t('tenantCompletion.industryPackNone')}</p>
                    {canEdit && <Link to={`/platform/tenants/${tenantId}/edit?section=deployment`}>{t('tenantCompletion.editDeployment')}</Link>}
                  </section>
                </div>
              </section>
            </>
          )}
          {(tab === 'subscription' || retainSubscription) && (
            <div hidden={tab !== 'subscription'}>
              <TenantSubscriptionPanel
                tenantId={tenantId}
                visible={tab === 'subscription'}
                editable={canEdit && tenant.status !== 'pending_deletion'}
                onRetainChange={setRetainSubscription}
                onSaved={() => setRevision((value) => value + 1)}
              />
            </div>
          )}
          {tab === 'usage' && <TenantUsagePanel usage={overview.usage} portalAssigned={overview.health.portal_assigned} />}
          {tab === 'contacts' && <TenantIdentityPanel tenantId={tenantId} />}
          {tab === 'workbench' && <div className="settings-page">
            <DeviceLicensePanel key={tenantId} tenantId={tenantId} platform editable={tenant.status !== 'deleted'} />
            <WorkbenchPolicyPanel key={`policy-${tenantId}`} tenantId={tenantId} platform editable={tenant.status !== 'deleted'} />
          </div>}
          {tab === 'app-management' && <div className="settings-page">
            <section className="panel">
              <h2>{t('marketplace.title')}</h2>
              <Link className="secondary-button" to={`${MARKETPLACE}/installed?tenant=${tenantId}`}>
                {t('marketplace.installed')}
              </Link>
            </section>
            <PlatformAppMountPanel key={tenantId} app="devauto" tenantId={tenantId}
              canEnable={['trial', 'active', 'grace'].includes(tenant.status)} />
          </div>}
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
