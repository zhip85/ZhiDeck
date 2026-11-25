import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import {
  ArrowLeft,
  Plus,
  X,
} from 'lucide-react'
import { Link, matchPath, useLocation, useNavigate } from 'react-router-dom'
import { apiRequest } from '../../api'
import type { PlatformOperation, PlatformTenant } from '../../types'
import { enumLabel } from '../../i18n'
import { TenantProvisioningProgress } from './TenantProvisioningProgress'
import { TenantEditPage } from './TenantEditPage'
import { TenantDetailPage } from './TenantDetailPage'
import { TenantCreateWizard } from './TenantCreateWizard'
import type { Provisioning } from './TenantProvisioningProgress'
import { useTranslation } from 'react-i18next'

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


const PORTAL_MODES = [['named', '指定用户'], ['active', '按月活跃'], ['unlimited', '全员不限']] as const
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
  const [lifecycleAction, setLifecycleAction] = useState('')
  const [lifecycleReason, setLifecycleReason] = useState('')
  const [lifecycleSubmitting, setLifecycleSubmitting] = useState(false)
  const [reviewingOperation, setReviewingOperation] = useState('')
  const [portalDefaults, setPortalDefaults] = useState<PortalDefaults>({})
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [resending, setResending] = useState('')
  const isNew = location.pathname === '/platform/tenants/new'
  const provisioningId = isNew ? new URLSearchParams(location.search).get('provision') : null
  const editId = matchPath('/platform/tenants/:id/edit', location.pathname)?.params.id ?? null
  const directoryUrl = `/api/v1/platform/tenant-directory?limit=20&offset=${directoryPage * 20}&sort=${directorySort}`

  useEffect(() => {
    let active = true
    Promise.all([
      editId ? apiRequest<PlatformTenant>(`/api/v1/platform/tenants/${editId}`).then((item) => ({ items: [item], total: 1 })) : isNew ? Promise.resolve({ items: [] as PlatformTenant[], total: 0 }) : apiRequest<{ items: PlatformTenant[]; total: number }>(directoryUrl),
      apiRequest<PlatformOperation[]>('/api/v1/platform/operations?status=pending'),
      apiRequest<{ code: string; name_zh: string; status: string }[]>('/api/v1/platform/industries'),
      apiRequest<PlanRow[]>('/api/v1/platform/plans'),
      !editId && !isNew ? apiRequest<Record<string, number>>('/api/v1/platform/tenant-directory/status-counts') : Promise.resolve({}),
    ])
      .then(([tenantResult, operationResult, industryResult, planResult, counts]) => {
        if (!active) return
        const defaults = portalDefaultsOf(planResult)
        setPortalDefaults(defaults)
        setCreateForm((current) => ({ ...current, ...defaults[current.plan] }))
        setTenants(tenantResult.items); setDirectoryTotal(tenantResult.total); setDirectoryCounts(counts)
        setLoadedDirectoryUrl(editId ? editId : isNew ? 'new' : directoryUrl)
        setOperations(operationResult)
        setIndustries(industryResult.filter((item) => item.status === 'active'))
      })
      .catch((requestError: Error) => {
        if (!active) return
        setTenants([]); setError(requestError.message); setLoadedDirectoryUrl(editId ? editId : isNew ? 'new' : directoryUrl)
      })
      .finally(() => active && setLoading(false))
    return () => {
      active = false
    }
  }, [location.pathname, directoryUrl, isNew, editId])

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
    const [tenantResult, operationResult, counts] = await Promise.all([
      apiRequest<{ items: PlatformTenant[]; total: number }>(directoryUrl),
      apiRequest<PlatformOperation[]>('/api/v1/platform/operations?status=pending'),
      apiRequest<Record<string, number>>('/api/v1/platform/tenant-directory/status-counts'),
    ])
    setTenants(tenantResult.items); setDirectoryTotal(tenantResult.total); setDirectoryCounts(counts)
    setOperations(operationResult)
  }


  function openLifecycle(tenant: PlatformTenant) {
    setLifecycleTenant(tenant)
    setLifecycleAction(tenant.available_actions[0]?.action ?? '')
    setLifecycleReason('')
  }

  const selectedAction = lifecycleTenant?.available_actions.find((item) => item.action === lifecycleAction)

  async function submitLifecycle(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!lifecycleTenant || !selectedAction) return
    setLifecycleSubmitting(true)
    setError('')
    setNotice('')
    try {
      const result = await apiRequest<{ tenant: PlatformTenant; operation: PlatformOperation | null }>(
        `/api/v1/platform/tenants/${lifecycleTenant.id}/lifecycle`,
        { method: 'POST', body: JSON.stringify({ action: selectedAction.action, reason: lifecycleReason }) },
      )
      await refresh()
      setNotice(result.operation ? '操作已记录，等待第二名平台管理员复核。' : `${result.tenant.name} 已更新为「${enumLabel('tenantStatus', result.tenant.status)}」。`)
      setLifecycleTenant(null)
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : '生命周期操作失败')
    } finally {
      setLifecycleSubmitting(false)
    }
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
      setNotice(`已重新发送开通邀请到 ${tenant.admin_invitation_email}，旧链接已失效。`)
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : '重发开通邀请失败')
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
      await refresh()
      setNotice(decision === 'approve' ? `已复核通过：${operation.target_tenant_name} ${operation.operation_label}。` : `已驳回：${operation.target_tenant_name} ${operation.operation_label}。`)
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : '复核失败')
    } finally {
      setReviewingOperation('')
    }
  }

  const detailId = matchPath('/platform/tenants/:id', location.pathname)?.params.id
  if (detailId && detailId !== 'new') return <TenantDetailPage key={detailId} tenantId={detailId} />
  return (
    <section className="platform-tenants-page">
      {provisioningId ? <TenantProvisioningProgress id={provisioningId} /> : isNew && <TenantCreateWizard error={error} form={createForm} industries={industries} onChange={(patch) => setCreateForm((current) => ({ ...current, ...patch, ...(patch.plan ? portalDefaults[patch.plan] : {}) }))} onSubmit={createTenant} submitting={submitting} />}
      {editId && (loading || loadedDirectoryUrl !== editId ? <div className="members-empty">正在读取企业…</div> : editing ? (
        <TenantEditPage key={editing.id} tenant={editing} industries={industries} />
      ) : (
        <><Link className="back-link" to="/platform/tenants"><ArrowLeft size={14} /> 返回租户列表</Link><p className="members-error" role="alert">没有找到这个企业，可能已被删除。</p></>
      ))}
      {!isNew && !editId && (<>
      <div className="platform-page-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-dot" />运营数据 · 租户</div>
          <h1>租户管理</h1>
          <p>所有企业工作区及其服务状态；新建租户、编辑资料或执行生命周期操作。</p>
        </div>
        <Link className="primary-button" to="/platform/tenants/new"><Plus size={16} /> 新建租户</Link>
      </div>
      {notice && <p className="tenant-success" role="status">{notice}</p>}
      {error && <p className="members-error" role="alert">{error}</p>}
      {operations.length > 0 && (
        <div className="panel tenants-list-panel">
          <div className="members-table-heading">
            <div><div className="section-kicker">双人复核</div><h2>待复核的高危操作</h2></div>
            <span className="tenant-role-chip">复核人不能是发起人 · 72 小时未处理自动驳回</span>
          </div>
          <div className="members-table-wrap">
            <table className="members-table">
              <thead><tr><th>企业</th><th>操作</th><th>原因</th><th>发起人</th><th>截止</th><th>复核</th></tr></thead>
              <tbody>{operations.map((operation) => {
                const ownRequest = operation.requested_by_id === currentUserId
                return (
                  <tr key={operation.id}>
                    <td><strong className="tenant-name-cell">{operation.target_tenant_name}</strong></td>
                    <td>{operation.operation_label}<small className="platform-tenant-slug">{enumLabel('tenantStatus', operation.from_status)} → {enumLabel('tenantStatus', operation.to_status)}</small></td>
                    <td>{operation.reason}</td>
                    <td>{operation.requested_by_name}</td>
                    <td>{new Date(operation.expires_at).toLocaleString('zh-CN')}</td>
                    <td className="member-actions-cell">
                      {ownRequest ? <span className="role-text">等待他人复核</span> : (
                        <>
                          <button className="tenant-status-action" disabled={reviewingOperation === operation.id} onClick={() => void reviewOperation(operation, 'approve')} type="button">通过并执行</button>{' '}
                          <button className="tenant-status-action suspend" disabled={reviewingOperation === operation.id} onClick={() => void reviewOperation(operation, 'reject')} type="button">驳回</button>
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
      <div className="panel tenants-list-panel">
        <div className="members-table-heading">
          <div><div className="section-kicker">租户生命周期</div><h2>所有企业 · {directoryTotal}</h2>
            <p>{Object.entries(directoryCounts).map(([status, count]) => `${enumLabel('tenantStatus', status)} ${count}`).join(' · ')}</p></div>
          <label>{t('tenantCompletion.sort')} <select value={directorySort} onChange={(event) => { setDirectoryPage(0); setDirectorySort(event.target.value as 'created' | 'expiry') }}><option value="created">{t('tenantCompletion.recentlyCreated')}</option><option value="expiry">{t('tenantCompletion.expiryDate')}</option></select></label>
        </div>
        {loading || loadedDirectoryUrl !== directoryUrl ? <div className="members-empty">正在读取企业列表…</div> : tenants.length === 0 ? <div className="members-empty">还没有企业工作区。</div> : (
          <div className="members-table-wrap">
            <table className="members-table">
              <thead><tr><th>企业</th><th>首位企业管理员</th><th>套餐 / 区域</th><th>控制台席位</th><th>AI 门户席位</th><th>成员数</th><th>状态</th><th>操作</th></tr></thead>
              <tbody>{tenants.map((tenant) => (
                <tr key={tenant.id}>
                  <td><Link className="tenant-name-cell" to={`/platform/tenants/${tenant.id}`}>{tenant.name}</Link><small className="platform-tenant-slug">{tenant.slug}</small></td>
                  <td>{tenant.admin_name ? <span className="platform-admin-cell"><strong>{tenant.admin_name}</strong><small>{tenant.admin_email}</small></span> : tenant.admin_invitation_id ? (
                    <span className="platform-admin-cell">
                      <strong>{tenant.admin_invitation_name ?? tenant.admin_invitation_email}</strong>
                      <small>{tenant.admin_invitation_email}</small>
                      <small className={tenant.admin_invitation_status === 'expired' ? 'form-error' : 'role-text'}>
                        {tenant.admin_invitation_status === 'expired' ? '邀请已过期' : '邀请待接受'}
                        {tenant.admin_invitation_expires_at ? `（${tenant.admin_invitation_status === 'expired' ? '过期于' : '有效至'} ${new Date(tenant.admin_invitation_expires_at).toLocaleDateString()}）` : ''}
                      </small>
                      {tenant.status !== 'deleted' && <button className="tenant-status-action" disabled={resending === tenant.id} onClick={() => void resendAdminInvitation(tenant)} type="button">{resending === tenant.id ? '发送中…' : '重发邀请'}</button>}
                    </span>
                  ) : <span className="role-text">未设置</span>}</td>
                  <td><span className="platform-admin-cell"><strong>{enumLabel('plan', tenant.plan)}</strong><small>{enumLabel('region', tenant.region)}</small></span></td>
                  <td>{tenant.seat_limit}</td>
                  <td><span className="platform-admin-cell"><strong>{tenant.portal_mode === 'unlimited' ? '全员不限' : (tenant.portal_seats ?? 0).toLocaleString()}</strong><small>{PORTAL_MODES.find(([value]) => value === tenant.portal_mode)?.[1]}</small></span></td>
                  <td>{tenant.member_count}</td>
                  <td><span className={`member-status ${['trial', 'active', 'grace'].includes(tenant.status) ? 'active' : 'inactive'}`}><i />{enumLabel('tenantStatus', tenant.status)}</span>{tenant.status === 'trial' && tenant.trial_ends_at && <small className="platform-tenant-slug">试用至 {new Date(tenant.trial_ends_at).toLocaleDateString()}</small>}{tenant.status_note && <small className="tenant-status-note">{tenant.status_note}</small>}</td>
                  <td className="member-actions-cell">
                    {tenant.provisioning_id ? <Link className="tenant-status-action" to={`/platform/tenants/new?provision=${tenant.provisioning_id}`}>{t('provisioning.progress')}</Link> : tenant.status !== 'deleted' && <Link className="tenant-status-action" to={`/platform/tenants/${tenant.id}/edit`}>编辑</Link>}{' '}
                    {tenant.available_actions.length ? <button className="tenant-status-action" onClick={() => openLifecycle(tenant)} type="button">生命周期操作</button> : tenant.status === 'deleted' ? <span className="role-text">—</span> : null}
                  </td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
        <div className="tenant-form-actions"><button type="button" className="secondary-button" disabled={loading || loadedDirectoryUrl !== directoryUrl || directoryPage === 0} onClick={() => setDirectoryPage((page) => page - 1)}>{t('tenantCompletion.previousPage')}</button><span>{t('tenantCompletion.pageNumber', {page: directoryPage + 1})}</span><button type="button" className="secondary-button" disabled={loading || loadedDirectoryUrl !== directoryUrl || (directoryPage + 1) * 20 >= directoryTotal} onClick={() => setDirectoryPage((page) => page + 1)}>{t('tenantCompletion.nextPage')}</button></div>
      </div>
      </>)}
      {lifecycleTenant && (
        <div className="modal-backdrop" role="presentation" onClick={() => !lifecycleSubmitting && setLifecycleTenant(null)}>
          <form className="create-modal lifecycle-modal" role="dialog" aria-modal="true" aria-labelledby="lifecycle-title" onClick={(event) => event.stopPropagation()} onSubmit={submitLifecycle}>
            <button className="modal-close" type="button" aria-label="关闭" onClick={() => setLifecycleTenant(null)}><X size={18} /></button>
            <div className="section-kicker">生命周期操作</div>
            <h2 id="lifecycle-title">{selectedAction?.label ?? '选择操作'}</h2>
            <label>操作
              <select onChange={(event) => setLifecycleAction(event.target.value)} value={lifecycleAction}>
                {lifecycleTenant.available_actions.map((item) => <option key={item.action} value={item.action}>{item.label}</option>)}
              </select>
            </label>
            <p>{lifecycleTenant.name}：{enumLabel('tenantStatus', lifecycleTenant.status)} → {selectedAction ? enumLabel('tenantStatus', selectedAction.to_status) : '—'}。{selectedAction?.requires_review && '停用与删除需双人复核，并全程留痕。'}</p>
            <label>原因{selectedAction?.requires_review && <span className="required-mark"> *</span>}
              <textarea maxLength={500} onChange={(event) => setLifecycleReason(event.target.value)} required={selectedAction?.requires_review} rows={3} value={lifecycleReason} />
            </label>
            <button className={`primary-button${selectedAction?.requires_review ? ' danger-button' : ''}`} disabled={lifecycleSubmitting || !selectedAction || (selectedAction.requires_review && !lifecycleReason.trim())} type="submit">
              {lifecycleSubmitting ? '提交中…' : selectedAction?.requires_review ? '提交复核' : '确认'}
            </button>
          </form>
        </div>
      )}
    </section>
  )
}
