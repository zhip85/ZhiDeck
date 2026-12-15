import { useTranslation } from 'react-i18next'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { apiRequest } from '../../api'
import { enumLabel } from '../../i18n'
import type { PlatformTenant } from '../../types'
import { TenantIdentityPanel } from './TenantIdentityPanel'
type Profile = {
  row_version: number
  code: string
  opening: string
  country: string
  company_size: string
  customer_success_id: string | null
  admin_phone: string
}
type Fields = {
  name: string
  slug: string
  industry: string
  timezone: string
  country: string
  company_size: string
  customer_success_id: string
  admin_phone: string
}
export function TenantEditPage({
  tenant,
  industries,
}: {
  tenant: PlatformTenant
  industries: {
    code: string
    name_zh: string
    name_en?: string
  }[]
}) {
  const { t, i18n } = useTranslation('platform')
  const LABELS: Record<keyof Fields, string> = {
    name: t('tenantCompletion.companyName'),
    slug: t('tenantCompletion.subdomain'),
    industry: t('tenantCompletion.industry'),
    timezone: t('tenantCompletion.timeZone'),
    country: t('tenantCompletion.countryRegion'),
    company_size: t('tenantCompletion.companySize'),
    customer_success_id: t('tenantCompletion.customerSuccessOwner'),
    admin_phone: t('tenantCompletion.primaryAdministratorPhone'),
  }
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const section = params.get('section') ?? 'company'
  const [profile, setProfile] = useState<Profile | null>(null)
  const [initial, setInitial] = useState<Fields | null>(null)
  const [form, setForm] = useState<Fields | null>(null)
  const [owners, setOwners] = useState<
    {
      id: string
      name: string
    }[]
  >([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [requested, setRequested] = useState(false)
  useEffect(() => {
    let active = true
    async function load() {
      const [identity, migration] = await Promise.all([
        apiRequest<Profile>(`/api/v1/platform/tenants/${tenant.id}/profile`),
        apiRequest<{
          requested: boolean
        }>(`/api/v1/platform/tenants/${tenant.id}/migration-request`),
      ])
      const rows: {
        id: string
        name: string
      }[] = []
      let total = 1
      while (rows.length < total) {
        const page = await apiRequest<{
          items: typeof rows
          total: number
        }>(`/api/v1/platform/customer-success-candidates?limit=100&offset=${rows.length}`)
        rows.push(...page.items)
        total = page.total
        if (!page.items.length) break
      }
      if (!active) return
      const values = {
        name: tenant.name,
        slug: tenant.slug,
        industry: tenant.industry,
        timezone: tenant.timezone,
        country: identity.country,
        company_size: identity.company_size,
        customer_success_id: identity.customer_success_id ?? '',
        admin_phone: identity.admin_phone,
      }
      setProfile(identity)
      setInitial(values)
      setForm(values)
      setRequested(migration.requested)
      setOwners(rows)
    }
    void load().catch((err: Error) => {
      if (active) setError(err.message)
    })
    return () => {
      active = false
    }
  }, [tenant])
  const changes =
    form && initial ? (Object.keys(LABELS) as (keyof Fields)[]).filter((key) => form[key] !== initial[key]) : []
  function field(key: keyof Fields, value: string) {
    setForm((current) => current && { ...current, [key]: value })
  }
  const detail = `/platform/tenants/${tenant.id}`
  return (
    <section>
      <Link to={detail}>{t('tenantCompletion.backToTenantDetails')}</Link>
      <h1>
        {t('tenantCompletion.editTenant')}
        {tenant.name}
      </h1>
      <p>{t('tenantCompletion.savedChangesAreAuditedAdministratorsAndContactsAreManagedThroughVerifi')}</p>
      <nav aria-label={t('tenantCompletion.editSections')}>
        {[
          ['company', t('tenantCompletion.company')],
          ['contacts', t('tenantCompletion.tenantAdministrators')],
          ['deployment', t('tenantCompletion.deployment')],
          ['initialization', t('tenantCompletion.initialization')],
          ['confirm', t('tenantCompletion.reviewChanges')],
        ].map(([key, label]) => (
          <button
            type="button"
            key={key}
            aria-current={section === key ? 'page' : undefined}
            onClick={() => setParams({ section: key })}
          >
            {label}
          </button>
        ))}
        <Link to={`${detail}?tab=subscription`}>{t('tenantCompletion.planAndTermManageInTheSubscription')}</Link>
      </nav>
      {error && (
        <p role="alert" className="members-error">
          {error}
        </p>
      )}
      {section === 'contacts' && <TenantIdentityPanel tenantId={tenant.id} />}
      {form && profile && initial && (
        <form
          className="panel tenant-form-page"
          onInvalidCapture={(event) => {
            const input = event.target as HTMLInputElement
            if (input !== event.currentTarget.querySelector('input:invalid,select:invalid,textarea:invalid')) return
            const group = input.closest('fieldset')?.dataset.section
            if (group) {
              event.preventDefault()
              setParams({ section: group })
              requestAnimationFrame(() => input.focus())
            }
          }}
          onSubmit={async (event) => {
            event.preventDefault()
            setBusy(true)
            setError('')
            try {
              const body: Record<string, unknown> = {}
              for (const key of ['name', 'slug', 'industry', 'timezone'] as const)
                if (changes.includes(key)) body[key] = form[key]
              const metadata: Record<string, unknown> = { row_version: profile.row_version }
              for (const key of ['country', 'company_size', 'customer_success_id', 'admin_phone'] as const)
                if (changes.includes(key)) metadata[key] = form[key] || (key === 'customer_success_id' ? null : '')
              if (Object.keys(metadata).length > 1) body.profile = metadata
              await apiRequest(detail.replace('/platform', '/api/v1/platform'), {
                method: 'PATCH',
                body: JSON.stringify(body),
              })
              navigate(detail, { state: { notice: t('tenantCompletion.tenantInformationUpdated') } })
            } catch (err) {
              setError(err instanceof Error ? err.message : t('tenantCompletion.saveFailed'))
            } finally {
              setBusy(false)
            }
          }}
        >
          <div className="tenant-create-form">
            <fieldset data-section="company" hidden={section !== 'company'}>
              <legend>{t('tenantCompletion.company')}</legend>
              <label>
                {t('tenantCompletion.provisioningMethod')}
                <input readOnly value={t(`tenantIdentity.openings.${profile.opening}`, { defaultValue: '—' })} />
                <small>{t('tenantCompletion.useTheLifecycleActionOnTheDetailsPageToConvertATrialToActive')}</small>
              </label>
              <label>
                {t('tenantCompletion.tenantCode')}
                <input readOnly value={profile.code} />
              </label>
              <label>
                {t('tenantCompletion.companyName')}
                <input
                  required
                  minLength={2}
                  maxLength={160}
                  value={form.name}
                  onChange={(e) => field('name', e.target.value)}
                />
              </label>
              <label>
                {t('tenantCompletion.industry')}
                <select value={form.industry} onChange={(e) => field('industry', e.target.value)}>
                  {industries.map((row) => (
                    <option key={row.code} value={row.code}>
                      {i18n.language.startsWith('zh') ? row.name_zh : (row.name_en ?? row.name_zh)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t('tenantCompletion.countryRegion')}
                <input maxLength={80} value={form.country} onChange={(e) => field('country', e.target.value)} />
              </label>
              <label>
                {t('tenantCompletion.primaryAdministratorPhone')}
                <input
                  type="tel"
                  maxLength={40}
                  value={form.admin_phone}
                  onChange={(e) => field('admin_phone', e.target.value)}
                />
              </label>
              <label>
                {t('tenantCompletion.companySize')}
                <select value={form.company_size} onChange={(e) => field('company_size', e.target.value)}>
                  <option value="">{t('tenantCompletion.notProvided')}</option>
                  {['1-100', '100-500', '500-1000', '1000-5000', '5000+'].map((value) => (
                    <option key={value}>{value}</option>
                  ))}
                </select>
              </label>
              <label>
                {t('tenantCompletion.customerSuccessOwner')}
                <select value={form.customer_success_id} onChange={(e) => field('customer_success_id', e.target.value)}>
                  <option value="">{t('tenantCompletion.unassigned')}</option>
                  {form.customer_success_id && !owners.some((row) => row.id === form.customer_success_id) && (
                    <option value={form.customer_success_id}>{t('tenantCompletion.previousOwnerUnavailable')}</option>
                  )}
                  {owners.map((row) => (
                    <option key={row.id} value={row.id}>
                      {row.name}
                    </option>
                  ))}
                </select>
              </label>
            </fieldset>
            <fieldset data-section="deployment" hidden={section !== 'deployment'}>
              <legend>{t('tenantCompletion.deployment')}</legend>
              <p>
                {t('tenantCompletion.region123')}
                {enumLabel('modelRegion', tenant.region)}
                {t('tenantCompletion.sharedIsolationLocked')}
              </p>
              <p>{t('tenantCompletion.changesRequireAMigrationPlanAndDowntimeWindow')}</p>
              <button
                type="button"
                disabled={requested || busy}
                onClick={async () => {
                  setBusy(true)
                  try {
                    await apiRequest(`/api/v1/platform/tenants/${tenant.id}/migration-request`, { method: 'POST' })
                    setRequested(true)
                  } catch (err) {
                    setError(err instanceof Error ? err.message : t('tenantCompletion.requestFailed'))
                  } finally {
                    setBusy(false)
                  }
                }}
              >
                {requested ? t('tenantCompletion.migrationRequested') : t('tenantCompletion.requestMigration')}
              </button>
              <label>
                {t('tenantCompletion.subdomain')}
                <input
                  required
                  minLength={3}
                  maxLength={63}
                  pattern="[a-z0-9][a-z0-9-]*[a-z0-9]"
                  value={form.slug}
                  onChange={(e) => field('slug', e.target.value.toLowerCase())}
                />
              </label>
              <label>
                {t('tenantCompletion.timeZone')}
                <input
                  required
                  maxLength={64}
                  value={form.timezone}
                  onChange={(e) => field('timezone', e.target.value)}
                />
              </label>
            </fieldset>
            {section === 'initialization' && (
              <p>{t('tenantCompletion.createdDuringProvisioningRootOrganizationBuiltInRolesSecurityBaselineC')}</p>
            )}
          </div>
          {section === 'confirm' && (
            <>
              <h2>
                {t('tenantCompletion.pendingChanges')}
                {changes.length}
              </h2>
              {!changes.length && <p>{t('tenantCompletion.noChangesYet')}</p>}
              <ul>
                {changes.map((key) => (
                  <li key={key}>
                    {LABELS[key]}：<del>{initial[key] || t('tenantCompletion.notProvided')}</del> →{' '}
                    {form[key] || t('tenantCompletion.notProvided')}
                  </li>
                ))}
              </ul>
            </>
          )}
          <p>
            {changes.length}
            {t('tenantCompletion.unsavedChanges')}
          </p>
          <button type="submit" disabled={busy || !changes.length}>
            {busy ? t('tenantCompletion.saving') : t('tenantCompletion.saveChangesValue', { v0: changes.length })}
          </button>
        </form>
      )}
    </section>
  )
}
