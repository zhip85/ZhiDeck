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
import { TenantIdentityPanel } from './TenantIdentityPanel'
import type { Provisioning } from './TenantProvisioningProgress'
import { useTranslation } from 'react-i18next'

type TenantForm = {
  code: string
  country: string
  companySize: string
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

type PortalDefaults = Record<string, Pick<TenantForm, 'portalMode' | 'portalSeats' | 'portalOverage'>>
type PlanRow = { code: string; latest_version: number; versions: { version: number; entitlements: Record<string, unknown>; quotas: Record<string, number | null> }[] }

/** The AI portal grant a plan hands out by default: read from the platform's plan definitions, never hard-coded here. */
function portalDefaultsOf(plans: PlanRow[]): PortalDefaults {
  const result: PortalDefaults = {}
  for (const plan of plans) {
    const version = plan.versions.find((item) => item.version === plan.latest_version)
    if (!version) continue
    result[plan.code] = {
      portalMode: (version.entitlements.portal_mode as TenantForm['portalMode']) ?? 'named',
      portalSeats: version.quotas.portal_seats == null ? '' : String(version.quotas.portal_seats),
      portalOverage: (version.entitlements.portal_overage as TenantForm['portalOverage']) ?? 'hard',
    }
  }
  return result
}

const PORTAL_MODES = [['named', '指定用户'], ['active', '按月活跃'], ['unlimited', '全员不限']] as const
const PORTAL_OVERAGES = [['hard', '硬限制'], ['grace_5', '宽限 5%'], ['grace_10', '宽限 10%']] as const

const EMPTY_FORM: TenantForm = {
  code: '', country: '', companySize: '',
  name: '', slug: '', adminName: '', adminEmail: '', adminPassword: '', sendAdminInvitation: false, seatLimit: 10, plan: 'standard',
  region: 'ap_singapore', timezone: 'UTC', industry: 'general_office', provisioning: 'formal', trialDays: 14, trialEndsAt: '',
  portalMode: 'named', portalSeats: '200', portalOverage: 'hard',
}

/** The tenant fields shared by the create form and the edit dialog (the edit dialog leaves the password optional). */
function TenantFields({ form, onChange, mode, status, memberCount, industries, adminSharedWith = [] }: {
  industries: { code: string; name_zh: string }[]
  form: TenantForm
  onChange: (patch: Partial<TenantForm>) => void
  mode: 'create' | 'edit'
  status?: string
  memberCount?: number
  adminSharedWith?: string[]
}) {
  const editing = mode === 'edit'
  const { t } = useTranslation('platform')
  return (
    <>
      <label>企业名称<input maxLength={160} minLength={2} onChange={(event) => onChange({ name: event.target.value })} placeholder="例如：Acme 科技" required value={form.name} /></label>
      <label>工作区标识<input maxLength={80} minLength={3} onChange={(event) => onChange({ slug: event.target.value.toLowerCase() })} pattern="[a-z0-9][a-z0-9-]{1,78}[a-z0-9]" placeholder="例如：acme-tech" required value={form.slug} /><small>小写字母、数字和连字符；用于识别工作区。</small></label>
      {editing && adminSharedWith.length > 0 && (
        <p className="assistants-notice" role="note">{t('tenantIdentity.inviteHint')}</p>
      )}
      <label>{t('tenantIdentity.code')}<input disabled={editing} maxLength={24} onChange={(event) => onChange({ code: event.target.value.toUpperCase() })} placeholder={form.slug.toUpperCase()} value={form.code} /><small>{t('tenantIdentity.codeHint')}</small></label>
      {!editing && <>
        <label>{t('tenantIdentity.country')}<input maxLength={80} value={form.country} onChange={(event) => onChange({ country: event.target.value })} /></label>
        <label>{t('tenantIdentity.size')}<select value={form.companySize} onChange={(event) => onChange({ companySize: event.target.value })}><option value="">—</option>{['1-100', '100-500', '500-1000', '1000-5000', '5000+'].map((item) => <option key={item} value={item}>{item}</option>)}</select></label>
      </>}
      <label>企业管理员姓名<input disabled={editing} maxLength={120} onChange={(event) => onChange({ adminName: event.target.value })} placeholder="例如：Alex Chen" required={!editing} value={form.adminName} /></label>
      <label>企业管理员邮箱<input disabled={editing} autoComplete="off" onChange={(event) => onChange({ adminEmail: event.target.value })} placeholder="admin@company.com" required={!editing} type="email" value={form.adminEmail} /></label>
      {!editing && <label>初始登录密码<input autoComplete="new-password" minLength={12} disabled={form.sendAdminInvitation} onChange={(event) => onChange({ adminPassword: event.target.value })} required={!form.sendAdminInvitation} type="password" value={form.adminPassword} /><small>{form.sendAdminInvitation ? '已改为发送开通邀请邮件：管理员将自行设置密码。' : '至少 12 位，请通过安全渠道交付给企业管理员。'}</small></label>}
      {!editing && (
        <label className="governance-inherit tenant-invite-toggle">
          <input checked={form.sendAdminInvitation} onChange={(event) => onChange({ sendAdminInvitation: event.target.checked, adminPassword: event.target.checked ? '' : form.adminPassword })} type="checkbox" />
          <span><strong>立即发送开通邀请邮件</strong><small>勾选后不设置初始密码：平台向管理员邮箱发送开通邀请（PLT-022），管理员通过邮件链接自行设置姓名与密码。可在「邮件投递」页查看发送状态。</small></span>
        </label>
      )}
      <label>{editing ? '席位上限' : '初始席位上限'}<input max={100000} min={1} onChange={(event) => onChange({ seatLimit: Number(event.target.value) })} required type="number" value={form.seatLimit} /><small>{editing ? `当前成员与待接受邀请共 ${memberCount ?? 0} 个；不能低于已使用的席位。` : '当前由平台按租户配置；后续套餐权益将接管此上限。'}</small></label>
      <label>套餐<select onChange={(event) => onChange({ plan: event.target.value })} value={form.plan}><option value="standard">标准版</option><option value="professional">专业版</option><option value="enterprise">企业版</option></select>{editing && <small>保存后立即按新套餐的权益生效。</small>}</label>
      <fieldset className="portal-grant-fields">
        <legend>AI 门户席位</legend>
        <small>员工使用 AI 门户的授权数量，与控制台席位分开计量；由租户管理员分配给员工。</small>
        <label>计费模式<select onChange={(event) => onChange({ portalMode: event.target.value as TenantForm['portalMode'] })} value={form.portalMode}>{PORTAL_MODES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        {form.portalMode === 'unlimited' ? <small>全员不限：不设门户席位上限，也不适用超额策略。</small> : (
          <>
            <label>门户席位数<input min={1} onChange={(event) => onChange({ portalSeats: event.target.value })} required type="number" value={form.portalSeats} />{Number(form.portalSeats) <= 0 && <small className="portal-grant-error" role="alert">门户席位数需大于 0</small>}</label>
            <label>席位用尽时<select onChange={(event) => onChange({ portalOverage: event.target.value as TenantForm['portalOverage'] })} value={form.portalOverage}>{PORTAL_OVERAGES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
          </>
        )}
      </fieldset>
      <label>数据区域<select disabled={editing} onChange={(event) => onChange({ region: event.target.value })} value={form.region}><option value="us_east">US-East</option><option value="eu_west">EU-West</option><option value="ap_singapore">AP-Singapore</option><option value="cn_beijing">CN-Beijing</option></select><small>{editing ? t('tenantIdentity.regionLocked') : '模型目录仅显示本区域可用模型。'}</small></label>
      <label>时区<input maxLength={64} onChange={(event) => onChange({ timezone: event.target.value })} placeholder="Asia/Shanghai" required value={form.timezone} /><small>使用 IANA 时区标识，例如 Asia/Shanghai、America/New_York 或 UTC。</small></label>
      <label>所属行业<select onChange={(event) => onChange({ industry: event.target.value })} value={form.industry}>{industries.map((item) => <option key={item.code} value={item.code}>{item.name_zh}</option>)}</select><small>来自平台行业字典；决定可继承的行业术语表与按行业下发的平台安全规则。</small></label>
      {!editing && <label>开通方式<select onChange={(event) => onChange({ provisioning: event.target.value as 'formal' | 'trial' })} value={form.provisioning}><option value="formal">正式</option><option value="trial">试用</option></select><small>试用到期后自动停用。</small></label>}
      {!editing && form.provisioning === 'trial' && <label>试用天数<input max={90} min={1} onChange={(event) => onChange({ trialDays: Number(event.target.value) })} type="number" value={form.trialDays} /></label>}
      {editing && status === 'trial' && <label>试用到期日<input onChange={(event) => onChange({ trialEndsAt: event.target.value })} required type="date" value={form.trialEndsAt} /><small>到期后自动停用。</small></label>}
    </>
  )
}

function formOfTenant(tenant: PlatformTenant): TenantForm {
  return {
    code: tenant.code ?? tenant.slug.toUpperCase(), country: '', companySize: '',
    name: tenant.name, slug: tenant.slug, adminName: tenant.admin_name ?? '', adminEmail: tenant.admin_email ?? '',
    adminPassword: '', sendAdminInvitation: false, seatLimit: tenant.seat_limit, plan: tenant.plan, region: tenant.region, industry: tenant.industry, provisioning: 'formal',
    timezone: tenant.timezone,
    trialDays: 14, trialEndsAt: tenant.trial_ends_at ? tenant.trial_ends_at.slice(0, 10) : '',
    portalMode: tenant.portal_mode as TenantForm['portalMode'], portalSeats: tenant.portal_seats == null ? '' : String(tenant.portal_seats),
    portalOverage: (tenant.portal_overage ?? 'hard') as TenantForm['portalOverage'],
  }
}

/** One page for both "new tenant" and "edit tenant": the same fields, the same layout, only the title, the password rules and the submit differ. */
function TenantFormPage({ mode, tenant, form, onChange, industries, error, submitting, onSubmit }: {
  mode: 'create' | 'edit'
  tenant?: PlatformTenant
  form: TenantForm
  onChange: (patch: Partial<TenantForm>) => void
  industries: { code: string; name_zh: string }[]
  error: string
  submitting: boolean
  onSubmit: (event: FormEvent<HTMLFormElement>) => void
}) {
  const editing = mode === 'edit'
  return (
    <>
      <Link className="back-link" to="/platform/tenants"><ArrowLeft size={14} /> 返回租户列表</Link>
      <div className="platform-page-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-dot" />运营数据 · 租户</div>
          <h1>{editing ? `编辑企业 · ${tenant?.name ?? ''}` : '新建租户'}</h1>
          <p>{editing ? '修改企业资料、管理员、套餐与席位；保存后立即生效。' : '创建企业工作区并开通首位企业管理员；平台账号不会加入该企业。'}</p>
        </div>
        {!editing && <span className="tenant-role-chip">不授予平台账号企业权限</span>}
      </div>
      <form className="panel tenant-form-page" onSubmit={onSubmit}>
        {!editing && <p className="organization-description">初始密码由平台管理员设置，创建后不会再次显示；请先记录并通过安全渠道交付，或改为发送开通邀请邮件。</p>}
        <div className="tenant-create-form">
          <TenantFields adminSharedWith={tenant?.admin_shared_with} form={form} industries={industries} memberCount={tenant?.member_count} mode={mode} onChange={onChange} status={tenant?.status} />
        </div>
        {error && <p className="members-error" role="alert">{error}</p>}
        <div className="tenant-form-actions">
          <Link className="secondary-button" to="/platform/tenants">取消</Link>
          <button className="primary-button" disabled={submitting} type="submit">{editing ? (submitting ? '保存中…' : '保存') : (<><Plus size={16} />{submitting ? '正在创建…' : '创建企业并开通管理员'}</>)}</button>
        </div>
      </form>
    </>
  )
}

export function PlatformTenantsPage({ currentUserId }: { currentUserId: string }) {
  const { t } = useTranslation('platform')
  const location = useLocation()
  const navigate = useNavigate()
  const [tenants, setTenants] = useState<PlatformTenant[]>([])
  const [createForm, setCreateForm] = useState<TenantForm>(EMPTY_FORM)
  const [loading, setLoading] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [operations, setOperations] = useState<PlatformOperation[]>([])
  const [industries, setIndustries] = useState<{ code: string; name_zh: string }[]>([{ code: 'general_office', name_zh: '通用办公' }])
  const [lifecycleTenant, setLifecycleTenant] = useState<PlatformTenant | null>(null)
  const [lifecycleAction, setLifecycleAction] = useState('')
  const [lifecycleReason, setLifecycleReason] = useState('')
  const [lifecycleSubmitting, setLifecycleSubmitting] = useState(false)
  const [reviewingOperation, setReviewingOperation] = useState('')
  const [portalDefaults, setPortalDefaults] = useState<PortalDefaults>({})
  const [editForm, setEditForm] = useState<TenantForm>(EMPTY_FORM)
  const [editSubmitting, setEditSubmitting] = useState(false)
  const [editError, setEditError] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [resending, setResending] = useState('')

  useEffect(() => {
    let active = true
    Promise.all([
      apiRequest<PlatformTenant[]>('/api/v1/platform/tenants'),
      apiRequest<PlatformOperation[]>('/api/v1/platform/operations?status=pending'),
      apiRequest<{ code: string; name_zh: string; status: string }[]>('/api/v1/platform/industries'),
      apiRequest<PlanRow[]>('/api/v1/platform/plans'),
    ])
      .then(([tenantResult, operationResult, industryResult, planResult]) => {
        if (!active) return
        const defaults = portalDefaultsOf(planResult)
        setPortalDefaults(defaults)
        setCreateForm((current) => ({ ...current, ...defaults[current.plan] }))
        setTenants(tenantResult)
        setOperations(operationResult)
        setIndustries(industryResult.filter((item) => item.status === 'active'))
      })
      .catch((requestError: Error) => active && setError(requestError.message))
      .finally(() => active && setLoading(false))
    return () => {
      active = false
    }
  }, [location.pathname])

  // /platform/tenants = the list; /platform/tenants/new = create; /platform/tenants/{id}/edit = edit (same page component).
  const isNew = location.pathname === '/platform/tenants/new'
  const provisioningId = isNew ? new URLSearchParams(location.search).get('provision') : null
  const editId = matchPath('/platform/tenants/:id/edit', location.pathname)?.params.id ?? null
  const editing = editId ? tenants.find((item) => item.id === editId) ?? null : null

  useEffect(() => {
    if (isNew) setCreateForm({ ...EMPTY_FORM, ...portalDefaults[EMPTY_FORM.plan] })
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isNew])
  useEffect(() => {
    if (editing) { setEditForm(formOfTenant(editing)); setEditError('') }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editing?.id])
  useEffect(() => { setError(''); setEditError('') }, [location.pathname])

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
            slug: createForm.slug,
            admin_name: createForm.adminName,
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
    const [tenantResult, operationResult] = await Promise.all([
      apiRequest<PlatformTenant[]>('/api/v1/platform/tenants'),
      apiRequest<PlatformOperation[]>('/api/v1/platform/operations?status=pending'),
    ])
    setTenants(tenantResult)
    setOperations(operationResult)
  }

  async function submitEdit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!editing) return
    setEditSubmitting(true)
    setEditError('')
    try {
      const body: Record<string, unknown> = {}
      if (editForm.name.trim() !== editing.name) body.name = editForm.name.trim()
      if (editForm.slug !== editing.slug) body.slug = editForm.slug
      if (editForm.plan !== editing.plan) body.plan = editForm.plan
      if (editForm.seatLimit !== editing.seat_limit) body.seat_limit = editForm.seatLimit
      if (
        editForm.portalMode !== editing.portal_mode
        || (editForm.portalMode !== 'unlimited' && (Number(editForm.portalSeats) !== editing.portal_seats || editForm.portalOverage !== editing.portal_overage))
      ) {
        body.portal_mode = editForm.portalMode
        if (editForm.portalMode !== 'unlimited') {
          body.portal_seats = Number(editForm.portalSeats)
          body.portal_overage = editForm.portalOverage
        }
      }
      if (editForm.region !== editing.region) body.region = editForm.region
      if (editForm.timezone !== editing.timezone) body.timezone = editForm.timezone
      if (editForm.industry !== editing.industry) body.industry = editForm.industry
      if (editForm.adminName.trim() !== (editing.admin_name ?? '')) body.admin_name = editForm.adminName.trim()
      if (editForm.adminEmail.trim() !== (editing.admin_email ?? '')) body.admin_email = editForm.adminEmail.trim()
      if (editForm.adminPassword) body.admin_password = editForm.adminPassword
      if (editing.status === 'trial' && editForm.trialEndsAt && editForm.trialEndsAt !== (editing.trial_ends_at ?? '').slice(0, 10)) {
        body.trial_ends_at = new Date(`${editForm.trialEndsAt}T23:59:59`).toISOString()
      }
      if (Object.keys(body).length === 0) {
        navigate('/platform/tenants')
        return
      }
      const updated = await apiRequest<PlatformTenant>(`/api/v1/platform/tenants/${editing.id}`, { method: 'PATCH', body: JSON.stringify(body) })
      setTenants((current) => current.map((item) => (item.id === updated.id ? updated : item)))
      setNotice(`已更新 ${updated.name}。`)
      navigate('/platform/tenants')
    } catch (requestError) {
      setEditError(requestError instanceof Error ? requestError.message : '保存失败')
    } finally {
      setEditSubmitting(false)
    }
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

  return (
    <section className="platform-tenants-page">
      {provisioningId ? <TenantProvisioningProgress id={provisioningId} /> : isNew && <TenantFormPage error={error} form={createForm} industries={industries} mode="create" onChange={(patch) => setCreateForm((current) => ({ ...current, ...patch, ...(patch.plan ? portalDefaults[patch.plan] : {}) }))} onSubmit={createTenant} submitting={submitting} />}
      {editId && (loading ? <div className="members-empty">正在读取企业…</div> : editing ? (
        <><TenantFormPage error={editError} form={editForm} industries={industries} mode="edit" onChange={(patch) => setEditForm((current) => ({ ...current, ...patch, ...(patch.plan ? portalDefaults[patch.plan] : {}) }))} onSubmit={submitEdit} submitting={editSubmitting} tenant={editing} /><TenantIdentityPanel key={editing.id} tenantId={editing.id} /></>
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
          <div><div className="section-kicker">租户生命周期</div><h2>所有企业 · {tenants.length}</h2></div>
        </div>
        {loading ? <div className="members-empty">正在读取企业列表…</div> : tenants.length === 0 ? <div className="members-empty">还没有企业工作区。</div> : (
          <div className="members-table-wrap">
            <table className="members-table">
              <thead><tr><th>企业</th><th>首位企业管理员</th><th>套餐 / 区域</th><th>控制台席位</th><th>AI 门户席位</th><th>成员数</th><th>状态</th><th>操作</th></tr></thead>
              <tbody>{tenants.map((tenant) => (
                <tr key={tenant.id}>
                  <td><strong className="tenant-name-cell">{tenant.name}</strong><small className="platform-tenant-slug">{tenant.slug}</small></td>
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
