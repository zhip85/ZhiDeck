import { useTranslation } from 'react-i18next'
import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router-dom'
import type { TenantForm } from './PlatformTenantsPage'
import { apiRequest } from '../../api'
import { enumLabel } from '../../i18n'
function contractExpiry(start: string, months: number) {
  if (!start) return ''
  const [year, month, day] = start.split('-').map(Number)
  const last = new Date(Date.UTC(year, month - 1 + months + 1, 0)).getUTCDate()
  return new Date(Date.UTC(year, month - 1 + months, Math.min(day, last))).toISOString().slice(0, 10)
}
export function TenantCreateWizard({
  form,
  onChange,
  onSubmit,
  industries,
  submitting,
  error,
}: {
  form: TenantForm
  onChange: (patch: Partial<TenantForm>) => void
  onSubmit: (event: FormEvent<HTMLFormElement>) => void
  industries: {
    code: string
    name_zh: string
    name_en?: string
  }[]
  submitting: boolean
  error: string
}) {
  const { t, i18n } = useTranslation('platform')
  const addonLabels: Record<string, string> = {
    extra_points: t('tenantCompletion.additional1MillionPoints'),
    custom_domain: t('tenantCompletion.customDomainEntitlement'),
    byok: t('tenantCompletion.customerOwnedModelKeyEntitlement'),
    dynamic_team: t('tenantCompletion.betaDynamicTeams'),
  }
  const expiryPreview =
    form.provisioning === 'trial'
      ? form.contractStart
        ? new Date(Date.parse(`${form.contractStart}T00:00:00Z`) + form.trialDays * 86400000).toISOString().slice(0, 10)
        : ''
      : contractExpiry(form.contractStart, form.contractMonths)
  const STEPS = [
    t('tenantCompletion.company'),
    t('tenantCompletion.tenantAdministrators'),
    t('tenantCompletion.planAndTerm'),
    t('tenantCompletion.deployment'),
    t('tenantCompletion.initialization'),
    t('tenantCompletion.confirm'),
  ]
  const [step, setStep] = useState(0)
  const [completed, setCompleted] = useState(0)
  const codeManual = useRef(false)
  const slugManual = useRef(false)
  const [owners, setOwners] = useState<
    {
      id: string
      name: string
      email: string
    }[]
  >([])
  const [ownerError, setOwnerError] = useState('')
  const [validation, setValidation] = useState('')
  const [checking, setChecking] = useState(false)
  const [availabilityResult, setAvailabilityResult] = useState<{
    code: string
    slug: string
    code_error: string | null
    slug_error: string | null
  } | null>(null)
  const availability =
    availabilityResult?.code === form.code && availabilityResult.slug === form.slug ? availabilityResult : null
  const [seenError, setSeenError] = useState('')
  const [plans, setPlans] = useState<
    {
      code: string
      name: string
      price_text: string
      description: string
    }[]
  >([])
  if (error !== seenError) {
    setSeenError(error)
    if (/admin_|billing_|邮箱|管理员|密码/.test(error)) setStep(1)
    else if (/slug|标识|子域名|timezone|时区|区域|隔离/.test(error)) setStep(3)
    else if (/seat|portal|contract|trial_|席位|期限|日期|套餐|试用/.test(error)) setStep(2)
    else if (/code|name|industry|customer_success|编码|企业名称|行业|负责人/.test(error)) setStep(0)
  }
  useEffect(() => {
    let active = true
    if (!form.code || !form.slug) return
    const timer = setTimeout(() => {
      apiRequest<{
        code_error: string | null
        slug_error: string | null
      }>(`/api/v1/platform/tenant-identifiers?${new URLSearchParams({ code: form.code, slug: form.slug })}`)
        .then((result) => {
          if (active) setAvailabilityResult({ ...result, code: form.code, slug: form.slug })
        })
        .catch(() => {
          if (active) setAvailabilityResult(null)
        })
    }, 350)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [form.code, form.slug])
  useEffect(() => {
    let active = true
    apiRequest<typeof plans>('/api/v1/platform/plans')
      .then((result) => {
        if (active) setPlans(result)
      })
      .catch((err: Error) => {
        if (active) setOwnerError(err.message)
      })
    async function load() {
      const rows: {
        id: string
        name: string
        email: string
      }[] = []
      let total = 1
      while (active && rows.length < total) {
        const page = await apiRequest<{
          items: typeof rows
          total: number
        }>(`/api/v1/platform/customer-success-candidates?limit=100&offset=${rows.length}`)
        rows.push(...page.items)
        total = page.total
        if (!page.items.length) break
      }
      if (active) setOwners(rows)
    }
    void load().catch((err: Error) => {
      if (active) setOwnerError(err.message)
    })
    return () => {
      active = false
    }
  }, [])
  async function next(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setValidation('')
    if (step === 5) {
      const invalid =
        !form.name.trim() || form.name.trim().length < 2
          ? [0, t('tenantCompletion.enterACompanyName')]
          : !form.adminName.trim() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.adminEmail)
            ? [1, t('tenantCompletion.enterTheAdministratorNameAndAValidWorkEmail')]
            : !form.sendAdminInvitation && form.adminPassword.length < 12
              ? [1, t('tenantCompletion.theInitialPasswordMustContainAtLeast12Characters')]
              : !form.billingSamePrimary &&
                  (!form.billingName.trim() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.billingEmail))
                ? [1, t('tenantCompletion.enterTheBillingAdministratorNameAndAValidEmail')]
                : !Number.isInteger(form.seatLimit) ||
                    form.seatLimit < 1 ||
                    form.seatLimit > 100000 ||
                    !form.contractStart
                  ? [2, t('tenantCompletion.checkTheSeatCountAndStartDate')]
                  : form.portalMode !== 'unlimited' &&
                      (!Number.isInteger(Number(form.portalSeats)) || Number(form.portalSeats) < 1)
                    ? [2, t('tenantCompletion.portalSeatsMustBeAPositiveInteger')]
                    : null
      if (invalid) {
        setStep(Number(invalid[0]))
        setValidation(String(invalid[1]))
        return
      }
      try {
        new Intl.DateTimeFormat('en', { timeZone: form.timezone }).format()
      } catch {
        setStep(3)
        setValidation(t('tenantCompletion.enterAValidIanaTimeZone'))
        return
      }
    }
    if (step === 0 || step === 3 || step === 5) {
      setChecking(true)
      try {
        const result = await apiRequest<{
          code_error: string | null
          slug_error: string | null
        }>(`/api/v1/platform/tenant-identifiers?${new URLSearchParams({ code: form.code, slug: form.slug })}`)
        if (result.code_error) {
          setStep(0)
          setValidation(result.code_error)
          return
        }
        if (step !== 0 && result.slug_error) {
          setStep(3)
          setValidation(result.slug_error)
          return
        }
      } catch (err) {
        setValidation(err instanceof Error ? err.message : t('tenantCompletion.unableToValidateIdentifiers'))
        return
      } finally {
        setChecking(false)
      }
    }
    if (
      (step === 1 || step === 5) &&
      !form.billingSamePrimary &&
      form.billingEmail.trim().toLowerCase() === form.adminEmail.trim().toLowerCase()
    ) {
      setStep(1)
      setValidation(t('tenantCompletion.chooseThePrimaryAdministratorWhenTheEmailAddressesMatch'))
      return
    }
    if ((step === 2 || step === 5) && !form.billingSamePrimary && form.seatLimit < 2) {
      setStep(2)
      setValidation(t('tenantCompletion.aSeparateBillingAdministratorRequiresAtLeastTwoConsoleSeats'))
      return
    }
    if (step === 5) {
      onSubmit(event)
      return
    }
    setCompleted((value) => Math.max(value, step + 1))
    setStep((value) => value + 1)
  }
  return (
    <section>
      <Link to="/platform/tenants">{t('tenantCompletion.backToTenants')}</Link>
      <h1>{t('tenantCompletion.createTenant')}</h1>
      <nav aria-label={t('tenantCompletion.provisioningSteps')}>
        {STEPS.map((label, index) => (
          <button
            key={label}
            type="button"
            disabled={submitting || index > completed}
            aria-current={index === step ? 'step' : undefined}
            onClick={() => setStep(index)}
          >
            {index + 1}. {label}
          </button>
        ))}
      </nav>
      <form className="panel tenant-form-page" onSubmit={(event) => void next(event)}>
        <h2>
          {t('tenantCompletion.step')}
          {step + 1}
          {t('tenantCompletion.of6')}
          {STEPS[step]}
        </h2>
        <div className="tenant-create-form">
          {step === 0 && (
            <>
              <label>
                {t('tenantCompletion.provisioningMethod')}
                <select
                  value={form.provisioning}
                  onChange={(e) => onChange({ provisioning: e.target.value as TenantForm['provisioning'] })}
                >
                  <option value="formal">{t('tenantCompletion.active')}</option>
                  <option value="trial">{t('tenantCompletion.trial')}</option>
                </select>
              </label>
              <label>
                {t('tenantCompletion.companyName')}
                <input
                  required
                  minLength={2}
                  maxLength={160}
                  value={form.name}
                  onChange={(e) => {
                    const name = e.target.value
                    const ascii = name
                      .toLowerCase()
                      .replace(/[^a-z0-9]+/g, '-')
                      .slice(0, 24)
                      .replace(/^-+|-+$/g, '')
                    const generated =
                      ascii.length >= 3
                        ? ascii
                        : name.trim()
                          ? `tenant-${Array.from(name)
                              .reduce((hash, char) => (Math.imul(hash, 31) + char.charCodeAt(0)) >>> 0, 0)
                              .toString(36)}`
                          : ''
                    onChange({
                      name,
                      ...(!codeManual.current ? { code: generated.toUpperCase() } : {}),
                      ...(!slugManual.current ? { slug: generated } : {}),
                    })
                  }}
                />
              </label>
              <label>
                {t('tenantCompletion.tenantCode')}
                <input
                  required
                  maxLength={24}
                  pattern="[A-Z0-9][A-Z0-9-]*[A-Z0-9]"
                  value={form.code}
                  onChange={(e) => {
                    codeManual.current = true
                    onChange({ code: e.target.value.toUpperCase() })
                  }}
                />
              </label>
              {availability && <p role="status">{availability.code_error ?? t('tenantCompletion.codeAvailable')}</p>}
              <label>
                {t('tenantCompletion.industry')}
                <select value={form.industry} onChange={(e) => onChange({ industry: e.target.value })}>
                  {industries.map((row) => (
                    <option key={row.code} value={row.code}>
                      {i18n.language.startsWith('zh') ? row.name_zh : (row.name_en ?? row.name_zh)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t('tenantCompletion.companySize')}
                <select value={form.companySize} onChange={(e) => onChange({ companySize: e.target.value })}>
                  <option value="">{t('tenantCompletion.notProvided')}</option>
                  {['1-100', '100-500', '500-1000', '1000-5000', '5000+'].map((value) => (
                    <option key={value}>{value}</option>
                  ))}
                </select>
              </label>
              <label>
                {t('tenantCompletion.countryRegion')}
                <input maxLength={80} value={form.country} onChange={(e) => onChange({ country: e.target.value })} />
              </label>
              <label>
                {t('tenantCompletion.customerSuccessOwner')}
                <select
                  value={form.customerSuccessId}
                  onChange={(e) => onChange({ customerSuccessId: e.target.value })}
                >
                  <option value="">{t('tenantCompletion.unassigned')}</option>
                  {owners.map((owner) => (
                    <option key={owner.id} value={owner.id}>
                      {owner.name} · {owner.email}
                    </option>
                  ))}
                </select>
              </label>
              {ownerError && <p role="alert">{ownerError}</p>}
            </>
          )}
          {step === 1 && (
            <>
              <p>{t('tenantCompletion.thePrimaryAdministratorManagesMembersSecurityAndSsoSsoSetupIsNotAvaila')}</p>
              <label>
                {t('tenantCompletion.primaryAdministratorName')}
                <input
                  required
                  maxLength={120}
                  value={form.adminName}
                  onChange={(e) => onChange({ adminName: e.target.value })}
                />
              </label>
              <label>
                {t('tenantCompletion.workEmail')}
                <input
                  required
                  type="email"
                  value={form.adminEmail}
                  onChange={(e) => onChange({ adminEmail: e.target.value })}
                />
              </label>
              <label>
                {t('tenantCompletion.phone')}
                <input
                  type="tel"
                  maxLength={40}
                  value={form.adminPhone}
                  onChange={(e) => onChange({ adminPhone: e.target.value })}
                />
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={form.billingSamePrimary}
                  onChange={(e) => onChange({ billingSamePrimary: e.target.checked })}
                />
                {t('tenantCompletion.billingAdministratorIsThePrimaryAdministrator')}
              </label>
              {!form.billingSamePrimary && (
                <>
                  <label>
                    {t('tenantCompletion.billingAdministratorName')}
                    <input
                      required
                      maxLength={120}
                      value={form.billingName}
                      onChange={(e) => onChange({ billingName: e.target.value })}
                    />
                  </label>
                  <label>
                    {t('tenantCompletion.billingEmail')}
                    <input
                      required
                      type="email"
                      value={form.billingEmail}
                      onChange={(e) => onChange({ billingEmail: e.target.value })}
                    />
                  </label>
                  <p>{t('tenantCompletion.aSeparateBillingAdministratorReceivesAnInvitationAndUsesOneConsoleSeat')}</p>
                </>
              )}
              <label>
                <input
                  type="checkbox"
                  checked={form.sendAdminInvitation}
                  onChange={(e) => onChange({ sendAdminInvitation: e.target.checked, adminPassword: '' })}
                />
                {t('tenantCompletion.sendAnInvitationSoTheAdministratorCanSetAPassword')}
              </label>
              {!form.sendAdminInvitation && (
                <label>
                  {t('tenantCompletion.initialPassword')}
                  <input
                    required
                    minLength={12}
                    type="password"
                    autoComplete="new-password"
                    value={form.adminPassword}
                    onChange={(e) => onChange({ adminPassword: e.target.value })}
                  />
                </label>
              )}
            </>
          )}
          {step === 2 && (
            <>
              <label>
                {t('tenantCompletion.plan')}
                <select value={form.plan} onChange={(e) => onChange({ plan: e.target.value })}>
                  <option value="standard">{t('tenantCompletion.standard')}</option>
                  <option value="professional">{t('tenantCompletion.professional')}</option>
                  <option value="enterprise">{t('tenantCompletion.enterprise')}</option>
                </select>
              </label>
              {plans.map((plan) => (
                <section key={plan.code} aria-label={plan.name}>
                  <h3>
                    {plan.name} · {plan.price_text}
                  </h3>
                  <p>{plan.description}</p>
                </section>
              ))}
              <fieldset>
                <legend>{t('tenantCompletion.addOnsAndExceptions')}</legend>
                {[
                  ['extra_points', t('tenantCompletion.additional1MillionPoints')],
                  ['custom_domain', t('tenantCompletion.customDomainEntitlement')],
                  ['byok', t('tenantCompletion.customerOwnedModelKeyEntitlement')],
                  ['dynamic_team', t('tenantCompletion.betaDynamicTeams')],
                ].map(([code, label]) => (
                  <label key={code}>
                    <input
                      type="checkbox"
                      checked={form.addons.includes(code)}
                      onChange={(event) =>
                        onChange({
                          addons: event.target.checked
                            ? [...form.addons, code]
                            : form.addons.filter((item) => item !== code),
                        })
                      }
                    />
                    {label}
                  </label>
                ))}
                <small>
                  {t('tenantCompletion.thisConfiguresSubscriptionEntitlementsDomainAndCustomerOwnedKeySetupIs')}
                </small>
              </fieldset>
              <label>
                {t('tenantCompletion.consoleSeats')}
                <input
                  required
                  min={1}
                  max={100000}
                  type="number"
                  value={form.seatLimit}
                  onChange={(e) => onChange({ seatLimit: Number(e.target.value) })}
                />
              </label>
              <label>
                {t('tenantCompletion.startDate')}
                <input
                  required
                  type="date"
                  value={form.contractStart}
                  onChange={(e) => onChange({ contractStart: e.target.value })}
                />
              </label>
              {form.provisioning === 'trial' ? (
                <>
                  <label>
                    {t('tenantCompletion.trialDuration')}
                    <select value={form.trialDays} onChange={(e) => onChange({ trialDays: Number(e.target.value) })}>
                      {[14, 30, 60].map((days) => (
                        <option key={days} value={days}>
                          {days}
                          {t('tenantCompletion.days')}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    {t('tenantCompletion.trialExpiry')}
                    <input
                      readOnly
                      type="date"
                      value={
                        form.contractStart
                          ? new Date(Date.parse(`${form.contractStart}T00:00:00Z`) + form.trialDays * 86400000)
                              .toISOString()
                              .slice(0, 10)
                          : ''
                      }
                    />
                  </label>
                </>
              ) : (
                <>
                  <label>
                    {t('tenantCompletion.contractTerm')}
                    <select
                      value={form.contractMonths}
                      onChange={(e) => onChange({ contractMonths: Number(e.target.value) })}
                    >
                      {[12, 24, 36].map((months) => (
                        <option key={months} value={months}>
                          {months}
                          {t('tenantCompletion.months')}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    {t('tenantCompletion.contractExpiry')}
                    <input type="date" readOnly value={contractExpiry(form.contractStart, form.contractMonths)} />
                  </label>
                </>
              )}
              <label>
                {t('tenantCompletion.portalBillingMode')}
                <select
                  value={form.portalMode}
                  onChange={(e) => onChange({ portalMode: e.target.value as TenantForm['portalMode'] })}
                >
                  <option value="named">{t('tenantCompletion.namedUsers')}</option>
                  <option value="active">{t('tenantCompletion.monthlyActiveUsers')}</option>
                  <option value="unlimited">{t('tenantCompletion.unlimitedUsers')}</option>
                </select>
              </label>
              {form.portalMode !== 'unlimited' && (
                <>
                  <label>
                    {t('tenantCompletion.portalSeats')}
                    <input
                      required
                      min={1}
                      type="number"
                      value={form.portalSeats}
                      onChange={(e) => onChange({ portalSeats: e.target.value })}
                    />
                  </label>
                  <label>
                    {t('tenantCompletion.overagePolicy')}
                    <select
                      value={form.portalOverage}
                      onChange={(e) => onChange({ portalOverage: e.target.value as TenantForm['portalOverage'] })}
                    >
                      <option value="hard">{t('tenantCompletion.hardLimit')}</option>
                      <option value="grace_5">{t('tenantCompletion.5Grace')}</option>
                      <option value="grace_10">{t('tenantCompletion.10Grace')}</option>
                    </select>
                  </label>
                </>
              )}
            </>
          )}
          {step === 3 && (
            <>
              <label>
                {t('tenantCompletion.subdomain')}
                <input
                  required
                  minLength={3}
                  maxLength={63}
                  pattern="[a-z0-9][a-z0-9-]*[a-z0-9]"
                  value={form.slug}
                  onChange={(e) => {
                    slugManual.current = true
                    onChange({ slug: e.target.value.toLowerCase() })
                  }}
                />
              </label>
              {availability && (
                <p role="status">{availability.slug_error ?? t('tenantCompletion.subdomainAvailable')}</p>
              )}
              <label>
                {t('tenantCompletion.region')}
                <select value={form.region} onChange={(e) => onChange({ region: e.target.value })}>
                  {['ap_singapore', 'us_east', 'eu_west', 'cn_beijing'].map((value) => (
                    <option key={value} value={value}>
                      {enumLabel('modelRegion', value)}
                    </option>
                  ))}
                </select>
              </label>
              <p>
                {t('tenantCompletion.dataAndModelCallsAreRoutedByTheSelectedRegionAndInherit')}
                {
                  {
                    ap_singapore: 'PDPA',
                    us_east: 'CCPA',
                    eu_west: 'GDPR',
                    cn_beijing: t('tenantCompletion.piplGenerativeAiLabeling'),
                  }[form.region]
                }
                {t('tenantCompletion.complianceRules')}
              </p>
              <label>
                {t('tenantCompletion.timeZone')}
                <input required value={form.timezone} onChange={(e) => onChange({ timezone: e.target.value })} />
              </label>
              <label>
                {t('tenantCompletion.requestedIsolation')}
                <select
                  value={form.plan === 'enterprise' ? form.requestedIsolation : 'shared'}
                  onChange={(e) => onChange({ requestedIsolation: e.target.value as TenantForm['requestedIsolation'] })}
                >
                  <option value="shared">{t('tenantCompletion.shared')}</option>
                  <option disabled={form.plan !== 'enterprise'} value="enhanced">
                    {t('tenantCompletion.requestEnhanced')}
                  </option>
                  <option disabled={form.plan !== 'enterprise'} value="dedicated">
                    {t('tenantCompletion.requestDedicated')}
                  </option>
                </select>
              </label>
              <p>{t('tenantCompletion.provisioningUsesSharedIsolationEnhancedAndDedicatedIsolationAreNotAvai')}</p>
            </>
          )}
          {step === 4 && (
            <>
              <p>{t('tenantCompletion.industryPackNoneIndustryPacksAreNotAvailableYet')}</p>
              <ul>
                <li>{t('tenantCompletion.createTheRootOrganization')}</li>
                <li>{t('tenantCompletion.builtInRolesAndApprovalPolicies')}</li>
                <li>{t('tenantCompletion.inheritTheSecurityBaselineAndIndustryGlossary')}</li>
                <li>{t('tenantCompletion.initializeComponentTemplates')}</li>
                <li>{t('tenantCompletion.allocateTheSubscriptionAndQuotas')}</li>
              </ul>
            </>
          )}
          {step === 5 && (
            <>
              {[
                [
                  t('tenantCompletion.company'),
                  `${form.name} · ${form.code} · ${form.country} · ${form.companySize} · ${owners.find((row) => row.id === form.customerSuccessId)?.name ?? t('tenantCompletion.noCustomerSuccessOwner')}`,
                ],
                [
                  t('tenantCompletion.tenantAdministrators'),
                  t('tenantCompletion.valueValueBillingAdministratorValueValue', {
                    v0: form.adminName,
                    v1: form.adminEmail,
                    v2: form.billingSamePrimary
                      ? t('tenantCompletion.sameAsPrimaryAdministrator')
                      : `${form.billingName} · ${form.billingEmail}`,
                    v3: form.sendAdminInvitation
                      ? t('tenantCompletion.sendAnInvitationAfterProvisioning')
                      : t('tenantCompletion.signInWithTheInitialPassword'),
                  }),
                ],
                [
                  t('tenantCompletion.planAndTerm'),
                  t('tenantCompletion.valueValueConsoleSeatsValuePortalValueValueExceptionsValue', {
                    v0: enumLabel('plan', form.plan),
                    v1: form.seatLimit,
                    v2:
                      form.provisioning === 'trial'
                        ? t('tenantCompletion.valueDayTrialFromValue', { v0: form.contractStart, v1: form.trialDays })
                        : t('tenantCompletion.valueToValue', {
                            v0: form.contractStart,
                            v1: contractExpiry(form.contractStart, form.contractMonths),
                          }),
                    v3: t(`plans.portalModes.${form.portalMode}`),
                    v4: form.portalMode === 'unlimited' ? t('tenantCompletion.unlimited') : form.portalSeats,
                    v5: form.addons.map((code) => addonLabels[code] ?? code).join(' · ') || t('tenantCompletion.none'),
                  }),
                ],
                [
                  t('tenantCompletion.deployment'),
                  t('tenantCompletion.deploymentSummary', {
                    v0: form.slug,
                    v1: enumLabel('modelRegion', form.region),
                    v2:
                      form.requestedIsolation !== 'shared' && form.plan === 'enterprise'
                        ? t('tenantCompletion.requestValue', { v0: t(`tenantUi.isolation.${form.requestedIsolation}`) })
                        : '',
                  }),
                ],
                [
                  t('tenantCompletion.initialization'),
                  t('tenantCompletion.noIndustryPackInitialStatusValue', {
                    v0: form.provisioning === 'trial' ? t('tenantCompletion.trial') : t('tenantCompletion.active'),
                  }),
                ],
              ].map(([title, summary], index) => (
                <section key={title}>
                  <h3>{title}</h3>
                  <p>{summary}</p>
                  <button type="button" onClick={() => setStep(index)}>
                    {t('tenantCompletion.edit')}
                  </button>
                </section>
              ))}
            </>
          )}
        </div>
        {error && (
          <p className="members-error" role="alert">
            {error}
          </p>
        )}
        {validation && (
          <p className="members-error" role="alert">
            {validation}
          </p>
        )}
        <div className="tenant-form-actions">
          <button
            type="button"
            disabled={submitting || checking || step === 0}
            onClick={() => setStep((value) => value - 1)}
          >
            {t('tenantCompletion.previous')}
          </button>
          <button type="submit" className="primary-button" disabled={submitting || checking}>
            {checking
              ? t('tenantCompletion.validating')
              : step === 5
                ? submitting
                  ? t('tenantCompletion.creating')
                  : t('tenantCompletion.createTenant')
                : t('tenantCompletion.next')}
          </button>
        </div>
      </form>
      <aside className="panel">
        <h2>{t('tenantCompletion.liveSummary')}</h2>
        <p>
          {form.name || t('tenantCompletion.newTenant')} · {form.code || t('tenantCompletion.tenantCodeRequired')}
        </p>
        <p>
          {form.slug || t('tenantCompletion.subdomainRequired')} · {enumLabel('plan', form.plan)} · {form.seatLimit}
          {t('tenantCompletion.seats')}
        </p>
        <p>
          {form.adminEmail || t('tenantCompletion.primaryAdministratorRequired')} ·{' '}
          {form.provisioning === 'trial' ? t('tenantCompletion.trial') : t('tenantCompletion.active')}
        </p>
        <p>
          {t('tenantCompletion.expiryDate')}：{expiryPreview || '—'}
        </p>
        <p>
          {enumLabel('modelRegion', form.region)} · {t('tenantCompletion.shared')}
        </p>
        <p>{t('tenantCompletion.industryPackNone')}</p>
        <ol className="tenant-lifecycle-bar" aria-label={t('tenantCompletion.tenantLifecycle')}>
          {['trial', 'active', 'grace', 'read_only'].map((status) => (
            <li
              key={status}
              aria-current={status === (form.provisioning === 'trial' ? 'trial' : 'active') ? 'step' : undefined}
            >
              {enumLabel('tenantStatus', status)}
            </li>
          ))}
        </ol>
      </aside>
    </section>
  )
}
