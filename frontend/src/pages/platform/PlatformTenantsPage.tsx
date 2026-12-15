import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import {
  ArrowLeft,
  Plus,
} from 'lucide-react'
import { Link, matchPath, useLocation, useNavigate } from 'react-router-dom'
import { apiRequest } from '../../api'
import type { PlatformOperation, PlatformTenant } from '../../types'
import { currentLocale, enumLabel } from '../../i18n'
import { TenantProvisioningProgress } from './TenantProvisioningProgress'
import { TenantEditPage } from './TenantEditPage'
import { TenantDetailPage } from './TenantDetailPage'
import { TenantCreateWizard } from './TenantCreateWizard'
import { TenantLifecycleDialog } from './TenantLifecycleDialog'
import type { Provisioning } from './TenantProvisioningProgress'
import { useTranslation } from 'react-i18next'

function rejectedMessage(result: PromiseSettledResult<unknown>) {
  if (result.status !== 'rejected') return ''
  return result.reason instanceof Error ? result.reason.message : String(result.reason)
}

export type TenantForm = {
  addons: string[]
  adminPhone: string
  customerSuccessId: string
  requestedIsolation: 'shared' | 'enhanced' | 'dedicated'
  contractMonths: number
  billingSamePrimary: boolean
  billingName: string
  billingEmail: string
  code: string
  country: string
  companySize: string
  contractStart: string
  contractEnd: string
  name: string
  slug: string
  adminName: string
  adminEmail: string
  adminPassword: string
  sendAdminInvitation: boolean
  seatLimit: number
  plan: string
  region: string
  timezone: string
  industry: string
  provisioning: 'formal' | 'trial'
  trialDays: number
  trialEndsAt: string
  portalMode: 'named' | 'active' | 'unlimited'
  portalSeats: string
  portalOverage: 'hard' | 'grace_5' | 'grace_10'
}

type PortalDefaults = Record<string, Pick<TenantForm, 'portalMode' | 'portalSeats' | 'portalOverage'> & Partial<Pick<TenantForm, 'seatLimit'>>>
type PlanRow = { code: string; latest_version: number; versions: { version: number; entitlements: Record<string, unknown>; quotas: Record<string, number | null> }[] }

/** The AI portal grant a plan hands out by default: read from the platform's plan definitions, never hard-coded here. */
function portalDefaultsOf(plans: PlanRow[]): PortalDefaults {
  const result: PortalDefaults = {}
  for (const plan of plans) {
    const version = plan.versions.find((item) => item.version === plan.latest_version)
    if (!version) continue
    result[plan.code] = {
      ...(version.quotas.seats != null ? { seatLimit: version.quotas.seats } : {}),
      portalMode: (version.entitlements.portal_mode as TenantForm['portalMode']) ?? 'named',
      portalSeats: version.quotas.portal_seats == null ? '' : String(version.quotas.portal_seats),
      portalOverage: (version.entitlements.portal_overage as TenantForm['portalOverage']) ?? 'hard',
    }
  }
  return result
}


const EMPTY_FORM: TenantForm = {
  addons: [],
  adminPhone: '',
  customerSuccessId: '', requestedIsolation: 'shared',
  contractMonths: 12,
  billingSamePrimary: true, billingName: '', billingEmail: '',
  code: '', country: 'Singapore', companySize: '1000-5000', contractStart: new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10), contractEnd: '',
  name: '', slug: '', adminName: '', adminEmail: '', adminPassword: '', sendAdminInvitation: true, seatLimit: 50, plan: 'professional',
  region: 'ap_singapore', timezone: 'UTC', industry: 'general_office', provisioning: 'formal', trialDays: 30, trialEndsAt: '',
  portalMode: 'named', portalSeats: '200', portalOverage: 'hard',
}

export function PlatformTenantsPage({ currentUserId }: { currentUserId: string }) {
  const { t } = useTranslation('platform')
  const location = useLocation()
  const navigate = useNavigate()
  const [tenants, setTenants] = useState<PlatformTenant[]>([])
  const [directoryTotal, setDirectoryTotal] = useState(0)
  const [directoryCounts, setDirectoryCounts] = useState<Record<string, number>>({})
  const [directoryPage, setDirectoryPage] = useState(0)
  const [directorySort, setDirectorySort] = useState<'created' | 'expiry'>('created')
  const [createForm, setCreateForm] = useState<TenantForm>(EMPTY_FORM)
  const [loading, setLoading] = useState(true)
  const [loadedDirectoryUrl, setLoadedDirectoryUrl] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [operations, setOperations] = useState<PlatformOperation[]>([])
  const [industries, setIndustries] = useState<{ code: string; name_zh: string }[]>([{ code: 'general_office', name_zh: '通用办公' }])
  const [lifecycleTenant, setLifecycleTenant] = useState<PlatformTenant | null>(null)
  const [directoryError, setDirectoryError] = useState('')
  const [retryCount, setRetryCount] = useState(0)
  const [reviewingOperation, setReviewingOperation] = useState('')
  const [portalDefaults, setPortalDefaults] = useState<PortalDefaults>({})
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [resending, setResending] = useState('')
  const isNew = location.pathname === '/platform/tenants/new'
  const provisioningId = isNew ? new URLSearchParams(location.search).get('provision') : null
  const editId = matchPath('/platform/tenants/:id/edit', location.pathname)?.params.id ?? null
  const detailId = matchPath('/platform/tenants/:id', location.pathname)?.params.id
  const directoryUrl = `/api/v1/platform/tenant-directory?limit=20&offset=${directoryPage * 20}&sort=${directorySort}`

  useEffect(() => {
    if (detailId && !isNew) return
    let active = true
    Promise.allSettled([
      editId ? apiRequest<PlatformTenant>(`/api/v1/platform/tenants/${editId}`).then((item) => ({ items: [item], total: 1 })) : isNew ? Promise.resolve({ items: [] as PlatformTenant[], total: 0 }) : apiRequest<{ items: PlatformTenant[]; total: number }>(directoryUrl),
      apiRequest<PlatformOperation[]>('/api/v1/platform/operations?status=pending'),
      apiRequest<{ code: string; name_zh: string; status: string }[]>('/api/v1/platform/industries'),
      apiRequest<PlanRow[]>('/api/v1/platform/plans'),
      !editId && !isNew ? apiRequest<Record<string, number>>('/api/v1/platform/tenant-directory/status-counts') : Promise.resolve({}),
    ])
      .then(([tenantResult, operationResult, industryResult, planResult, countsResult]) => {
        if (!active) return
        if (tenantResult.status === 'fulfilled') {
          setDirectoryError('')
          setTenants(tenantResult.value.items); setDirectoryTotal(tenantResult.value.total)
        } else {
          setTenants([])
          setDirectoryError(rejectedMessage(tenantResult))
        }
        setLoadedDirectoryUrl(editId ? editId : isNew ? 'new' : directoryUrl)
        if (operationResult.status === 'fulfilled') setOperations(operationResult.value)
        if (industryResult.status === 'fulfilled') setIndustries(industryResult.value.filter((item) => item.status === 'active'))
        if (planResult.status === 'fulfilled') {
          const defaults = portalDefaultsOf(planResult.value)
          setPortalDefaults(defaults)
          setCreateForm((current) => ({ ...current, ...defaults[current.plan] }))
        }
        if (countsResult.status === 'fulfilled') setDirectoryCounts(countsResult.value)
        const failed = [operationResult, industryResult, planResult, countsResult].find((result) => result.status === 'rejected')
        if (failed) setError(rejectedMessage(failed))
        else setError('')
      })
      .finally(() => active && setLoading(false))
    return () => {
      active = false
    }
  }, [location.pathname, directoryUrl, isNew, editId, detailId, retryCount])

  // /platform/tenants = the list; /platform/tenants/new = create; /platform/tenants/{id}/edit = edit (same page component).
  const editing = editId ? tenants.find((item) => item.id === editId) ?? null : null

  useEffect(() => {
    if (isNew) setCreateForm({ ...EMPTY_FORM, ...portalDefaults[EMPTY_FORM.plan] })
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isNew])
  useEffect(() => { setError('') }, [location.pathname])

  async function createTenant(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSubmitting(true)
    setError('')
    setNotice('')
    try {
      const created = await apiRequest<Provisioning>(
        '/api/v1/platform/tenant-provisionings',
        {
          method: 'POST',
          body: JSON.stringify({
            name: createForm.name,
            code: createForm.code || undefined,
            country: createForm.country,
            company_size: createForm.companySize,
            customer_success_id: createForm.customerSuccessId || null,
            requested_isolation: createForm.plan === 'enterprise' ? createForm.requestedIsolation : 'shared',
            contract_months: createForm.provisioning === 'formal' ? createForm.contractMonths : undefined,
            billing_same_primary: createForm.billingSamePrimary,
            billing_name: createForm.billingSamePrimary ? undefined : createForm.billingName,
            billing_email: createForm.billingSamePrimary ? undefined : createForm.billingEmail,
            contract_start: createForm.provisioning === 'formal' && createForm.contractStart ? createForm.contractStart : null,
            contract_end: createForm.provisioning === 'formal' && createForm.contractEnd ? createForm.contractEnd : null,
            slug: createForm.slug,
            admin_name: createForm.adminName,
            addons: createForm.addons,
            admin_phone: createForm.adminPhone,
            admin_email: createForm.adminEmail,
            admin_password: createForm.sendAdminInvitation ? undefined : createForm.adminPassword,
            send_admin_invitation: createForm.sendAdminInvitation,
            seat_limit: createForm.seatLimit,
            plan: createForm.plan,
            region: createForm.region,
            timezone: createForm.timezone,
            industry: createForm.industry,
            provisioning: createForm.provisioning,
            trial_days: createForm.provisioning === 'trial' ? createForm.trialDays : undefined,
            trial_start: createForm.provisioning === 'trial' ? createForm.contractStart : undefined,
            portal_mode: createForm.portalMode,
            portal_seats: createForm.portalMode === 'unlimited' ? undefined : Number(createForm.portalSeats),
            portal_overage: createForm.portalMode === 'unlimited' ? undefined : createForm.portalOverage,
          }),
        },
      )
      setCreateForm({ ...EMPTY_FORM, ...portalDefaults[EMPTY_FORM.plan] })
      navigate(`/platform/tenants/new?provision=${created.id}`)
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : '创建企业失败')
    } finally {
      setSubmitting(false)
    }
  }

  async function refresh() {
    const [tenantResult, operationResult, countsResult] = await Promise.allSettled([
      apiRequest<{ items: PlatformTenant[]; total: number }>(directoryUrl),
      apiRequest<PlatformOperation[]>('/api/v1/platform/operations?status=pending'),
      apiRequest<Record<string, number>>('/api/v1/platform/tenant-directory/status-counts'),
    ])
    if (tenantResult.status === 'fulfilled') {
      setTenants(tenantResult.value.items); setDirectoryTotal(tenantResult.value.total)
    }
    if (operationResult.status === 'fulfilled') setOperations(operationResult.value)
    if (countsResult.status === 'fulfilled') setDirectoryCounts(countsResult.value)
    const failed = [tenantResult, operationResult, countsResult].find((result) => result.status === 'rejected')
    return failed ? rejectedMessage(failed) : ''
  }


  async function resendAdminInvitation(tenant: PlatformTenant) {
    if (!tenant.admin_invitation_id) return
    setResending(tenant.id)
    setError('')
    setNotice('')
    try {
      const updated = await apiRequest<PlatformTenant>(
        `/api/v1/platform/tenants/${tenant.id}/admin-invitations/${tenant.admin_invitation_id}/resend`,
        { method: 'POST', body: JSON.stringify({}) },
      )
      setTenants((current) => current.map((item) => (item.id === updated.id ? updated : item)))
      setNotice(t('tenantUi.resent', { email: tenant.admin_invitation_email }))
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('tenantUi.resendFailed'))
    } finally {
      setResending('')
    }
  }

  async function reviewOperation(operation: PlatformOperation, decision: 'approve' | 'reject') {
    setReviewingOperation(operation.id)
    setError('')
    setNotice('')
    try {
      await apiRequest<PlatformOperation>(
        `/api/v1/platform/operations/${operation.id}/${decision}`,
        { method: 'POST', body: JSON.stringify({}) },
      )
      const refreshError = await refresh()
      const actionLabel = t(`tenantUi.actions.${operation.operation}`, { defaultValue: operation.operation_label })
      setNotice(decision === 'approve' ? t('tenantUi.reviewApprovedNotice', { tenant: operation.target_tenant_name, operation: actionLabel }) : t('tenantUi.reviewRejectedNotice', { tenant: operation.target_tenant_name, operation: actionLabel }))
      if (refreshError) setError(refreshError)
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('tenantUi.reviewFailed'))
    } finally {
      setReviewingOperation('')
    }
  }

  if (detailId && detailId !== 'new') return <TenantDetailPage key={detailId} tenantId={detailId} />
  const directoryLoading = loading || loadedDirectoryUrl !== directoryUrl
  const number = new Intl.NumberFormat(currentLocale())
  const retryDirectory = () => {
    setLoading(true)
    setDirectoryError('')
    setRetryCount((value) => value + 1)
  }
  return (
    <section className="platform-tenants-page">
      {provisioningId ? <TenantProvisioningProgress id={provisioningId} /> : isNew && <TenantCreateWizard error={error} form={createForm} industries={industries} onChange={(patch) => setCreateForm((current) => ({ ...current, ...patch, ...(patch.plan ? portalDefaults[patch.plan] : {}) }))} onSubmit={createTenant} submitting={submitting} />}
      {editId && (loading || loadedDirectoryUrl !== editId ? <div className="members-empty">正在读取企业…</div> : editing ? (
        <TenantEditPage key={editing.id} tenant={editing} industries={industries} />
      ) : (
        <><Link className="back-link" to="/platform/tenants"><ArrowLeft size={14} /> 返回租户列表</Link><p className="members-error" role="alert">{directoryError || t('tenantUi.missingTenant')}</p>{directoryError && <button type="button" className="secondary-button" onClick={retryDirectory}>{t('tenantUi.retry')}</button>}</>
      ))}
      {!isNew && !editId && (<>
      <div className="platform-page-heading">
        <div>
          <h1>{t('tenantUi.title')}</h1>
          <p>{t('tenantUi.subtitle')}</p>
        </div>
        <Link className="primary-button" to="/platform/tenants/new"><Plus size={16} /> {t('tenantCompletion.newTenant')}</Link>
      </div>
      {!directoryLoading && !directoryError && (
        <dl className="tenant-directory-counts panel" aria-label={t('tenantUi.directoryMetrics')}>
          <div><dt>{t('tenantUi.allTenants')}</dt><dd>{number.format(directoryTotal)}</dd></div>
          {Object.entries(directoryCounts).map(([status, count]) => (
            <div key={status}><dt>{enumLabel('tenantStatus', status)}</dt><dd>{number.format(count)}</dd></div>
          ))}
        </dl>
      )}
      {notice && <p className="tenant-success" role="status">{notice}</p>}
      {error && <p className="members-error" role="alert">{error}</p>}
      {operations.length > 0 && (
        <div className="panel tenants-list-panel">
          <div className="members-table-heading">
            <div><div className="section-kicker">{t('tenantUi.reviewKicker')}</div><h2>{t('tenantUi.reviewTitle')}</h2></div>
            <span className="tenant-role-chip">{t('tenantUi.reviewConstraint')}</span>
          </div>
          <div className="members-table-wrap">
            <table className="members-table">
              <thead><tr><th>{t('tenantUi.reviewCompany')}</th><th>{t('tenantUi.reviewOperation')}</th><th>{t('tenantUi.reason')}</th><th>{t('tenantUi.reviewRequester')}</th><th>{t('tenantUi.reviewDeadline')}</th><th>{t('tenantUi.reviewDecision')}</th></tr></thead>
              <tbody>{operations.map((operation) => {
                const ownRequest = operation.requested_by_id === currentUserId
                return (
                  <tr key={operation.id}>
                    <td><strong className="tenant-name-cell">{operation.target_tenant_name}</strong></td>
                    <td>{t(`tenantUi.actions.${operation.operation}`, { defaultValue: operation.operation_label })}<small className="platform-tenant-slug">{enumLabel('tenantStatus', operation.from_status)} → {enumLabel('tenantStatus', operation.to_status)}</small></td>
                    <td>{operation.reason}</td>
                    <td>{operation.requested_by_name}</td>
                    <td>{new Date(operation.expires_at).toLocaleString(currentLocale())}</td>
                    <td className="member-actions-cell">
                      {ownRequest ? <span className="role-text">{t('tenantUi.awaitingReviewByOthers')}</span> : (
                        <>
                          <button className="tenant-status-action" disabled={reviewingOperation === operation.id} onClick={() => void reviewOperation(operation, 'approve')} type="button">{t('tenantUi.reviewApprove')}</button>{' '}
                          <button className="tenant-status-action suspend" disabled={reviewingOperation === operation.id} onClick={() => void reviewOperation(operation, 'reject')} type="button">{t('tenantUi.reviewReject')}</button>
                        </>
                      )}
                    </td>
                  </tr>
                )
              })}</tbody>
            </table>
          </div>
        </div>
      )}
      <div className="panel tenants-list-panel tenant-directory-panel">
        <div className="members-table-heading">
          <h2 id="tenant-directory-title">{t('tenantUi.directory')}</h2>
          <label>{t('tenantCompletion.sort')} <select value={directorySort} onChange={(event) => { setDirectoryPage(0); setDirectorySort(event.target.value as 'created' | 'expiry') }}><option value="created">{t('tenantCompletion.recentlyCreated')}</option><option value="expiry">{t('tenantCompletion.expiryDate')}</option></select></label>
        </div>
        {directoryLoading ? <div className="members-empty" role="status">{t('tenantUi.loadingDirectory')}</div> : directoryError ? (
          <div className="members-empty">
            <p className="members-error" role="alert">{directoryError}</p>
            <button type="button" className="secondary-button" onClick={retryDirectory}>{t('tenantUi.retry')}</button>
          </div>
        ) : tenants.length === 0 ? (
          <div className="members-empty tenant-directory-empty">
            <h3>{t(directoryTotal === 0 ? 'tenantUi.emptyDirectory' : 'tenantUi.emptyPage')}</h3>
            {directoryTotal === 0 ? <>
              <p>{t('tenantUi.emptyDirectoryHint')}</p>
              <Link className="secondary-button" to="/platform/tenants/new">{t('tenantCompletion.createTenant')}</Link>
            </> : <button className="secondary-button" type="button" onClick={() => setDirectoryPage(0)}>{t('tenantUi.firstPage')}</button>}
          </div>
        ) : (
          <div className="members-table-wrap" role="region" aria-labelledby="tenant-directory-title" tabIndex={0}>
            <table className="members-table">
              <thead><tr>
                <th>{t('tenantCompletion.company')}</th><th>{t('tenantUi.primaryAdministrator')}</th><th>{t('tenantUi.planRegion')}</th>
                <th>{t('tenantCompletion.consoleSeats')}</th><th>{t('tenantCompletion.portalSeats')}</th><th>{t('tenantUi.members')}</th><th>{t('tenantUi.statusAndActions')}</th>
              </tr></thead>
              <tbody>{tenants.map((tenant) => (
                <tr key={tenant.id}>
                  <td><Link className="tenant-name-cell" to={tenant.provisioning_id ? `/platform/tenants/new?provision=${tenant.provisioning_id}` : `/platform/tenants/${tenant.id}`}>{tenant.name}</Link><small className="platform-tenant-slug">{tenant.code ? `${tenant.code} · ` : ''}{tenant.slug}</small></td>
                  <td>{tenant.admin_name ? <span className="platform-admin-cell"><strong>{tenant.admin_name}</strong><small>{tenant.admin_email}</small></span> : tenant.admin_invitation_id ? (
                    <span className="platform-admin-cell">
                      <strong>{tenant.admin_invitation_name ?? tenant.admin_invitation_email}</strong>
                      <small>{tenant.admin_invitation_email}</small>
                      <small className={tenant.admin_invitation_status === 'expired' ? 'form-error' : 'role-text'}>
                        {t(tenant.admin_invitation_status === 'expired' ? 'tenantUi.contactStatuses.expired' : 'tenantUi.contactStatuses.pending')}
                        {tenant.admin_invitation_expires_at && t(tenant.admin_invitation_status === 'expired' ? 'tenantUi.invitationExpiredOn' : 'tenantUi.invitationExpiresOn', {
                          date: new Date(tenant.admin_invitation_expires_at).toLocaleDateString(currentLocale()),
                        })}
                      </small>
                      {tenant.status !== 'deleted' && <button className="tenant-status-action" disabled={resending === tenant.id} onClick={() => void resendAdminInvitation(tenant)} type="button">{t(resending === tenant.id ? 'tenantUi.sending' : 'tenantCompletion.resendInvitation')}</button>}
                    </span>
                  ) : <span className="role-text">{t('tenantUi.noAdministrator')}</span>}</td>
                  <td><span className="platform-admin-cell"><strong>{enumLabel('plan', tenant.plan)}</strong><small>{enumLabel('modelRegion', tenant.region)}</small></span></td>
                  <td>{number.format(tenant.seat_limit)}</td>
                  <td><span className="platform-admin-cell">
                    {tenant.portal_mode !== 'unlimited' && <strong>{tenant.portal_seats == null ? '—' : number.format(tenant.portal_seats)}</strong>}
                    <span>{t(`plans.portalModes.${tenant.portal_mode}`, { defaultValue: '—' })}</span>
                  </span></td>
                  <td>{number.format(tenant.member_count)}</td>
                  <td>
                    <div className="tenant-status-actions">
                      <span className={`member-status ${['trial', 'active', 'grace'].includes(tenant.status) ? 'active' : 'inactive'}`}><i />{enumLabel('tenantStatus', tenant.status)}</span>
                      {tenant.provisioning_id ? <Link className="text-button" to={`/platform/tenants/new?provision=${tenant.provisioning_id}`}>{t('provisioning.progress')}</Link> : !['deleted', 'provisioning'].includes(tenant.status) && <Link className="text-button" to={`/platform/tenants/${tenant.id}/edit`}>{t('tenantCompletion.edit')}</Link>}
                      {tenant.available_actions.length > 0 && <button className="text-button" onClick={() => setLifecycleTenant(tenant)} type="button">{t('tenantCompletion.lifecycleAction')}</button>}
                    </div>
                    {tenant.status === 'trial' && tenant.trial_ends_at && <small className="platform-tenant-slug">{t('tenantUi.trialUntil', { date: new Date(tenant.trial_ends_at).toLocaleDateString(currentLocale()) })}</small>}
                    {tenant.status_note && <small className="tenant-status-note">{tenant.status_note}</small>}
                  </td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
        {!directoryError && directoryTotal > 20 && <div className="tenant-form-actions"><button type="button" className="secondary-button" disabled={loading || loadedDirectoryUrl !== directoryUrl || directoryPage === 0} onClick={() => setDirectoryPage((page) => page - 1)}>{t('tenantCompletion.previousPage')}</button><span>{t('tenantCompletion.pageNumber', {page: directoryPage + 1})}</span><button type="button" className="secondary-button" disabled={loading || loadedDirectoryUrl !== directoryUrl || (directoryPage + 1) * 20 >= directoryTotal} onClick={() => setDirectoryPage((page) => page + 1)}>{t('tenantCompletion.nextPage')}</button></div>}
      </div>
      </>)}
      {lifecycleTenant && <TenantLifecycleDialog tenant={lifecycleTenant} onClose={() => setLifecycleTenant(null)} onSaved={(result) => {
        setLifecycleTenant(null)
        setError('')
        setTenants((current) => current.map((tenant) => tenant.id === result.tenant.id ? result.tenant : tenant))
        setNotice(t(result.operation ? 'tenantCompletion.submittedForReviewByAnotherPlatformAdministrator' : 'tenantCompletion.lifecycleActionCompleted'))
        void refresh().then((refreshError) => { if (refreshError) setError(refreshError) })
      }} />}
    </section>
  )
}
