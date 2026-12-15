import { useTranslation } from 'react-i18next'
import { useEffect, useState } from 'react'
import { apiRequest, ApiRequestError } from '../../api'
import { ConfirmDialog } from '../../components/ConfirmDialog'
import { currentLocale } from '../../i18n'
import { formatTenantEntitlement, formatTenantOverages, tenantQuotaLabel } from './tenantSubscriptionLabels'

type Portal = { mode: string; seats: number | null; overage: string | null }
type Subscription = {
  plan_code: string
  plan_version: number
  quotas: Record<string, number | null>
  entitlements: Record<string, unknown>
  renews_at: string | null
  billing_cycle: string
  addons: Record<string, boolean>
  portal: Portal
}
type Plan = {
  code: string
  name: string
  price_text: string
  latest_version: number
  versions: { version: number; entitlements: Record<string, unknown> }[]
}
type Change = {
  plan_code: string
  version?: number
  seats: number | null
  addons?: string[]
  billing_cycle: string
  renews_at?: string | null
  portal_mode: string
  portal_seats?: number | null
  portal_overage?: string | null
}

const SEEDED_PRICE_KEYS = new Map([
  ['$499 / 月', 'standard'],
  ['$2,400 / 月', 'professional'],
  ['定制合同', 'enterprise'],
])

const ADDONS = {
  extra_points: 'tenantCompletion.additional1MillionPoints',
  custom_domain: 'tenantCompletion.customDomainEntitlement',
  byok: 'tenantCompletion.customerOwnedModelKeyEntitlement',
  dynamic_team: 'tenantBilling.dynamicTeams',
}

function snapshotDraft(subscription: Subscription) {
  return {
    plan: subscription.plan_code,
    seats: subscription.quotas.seats?.toString() ?? '',
    expiry: subscription.renews_at?.slice(0, 10) ?? '',
    portal: subscription.portal,
  }
}

export function TenantSubscriptionPanel({ tenantId, visible, editable, onRetainChange, onSaved }: {
  tenantId: string
  visible: boolean
  editable: boolean
  onRetainChange: (retain: boolean) => void
  onSaved: () => void
}) {
  const { t, i18n } = useTranslation('platform')
  const [plans, setPlans] = useState<Plan[] | null>(null)
  const [current, setCurrent] = useState<Subscription | null>(null)
  const [draft, setDraft] = useState<ReturnType<typeof snapshotDraft> | null>(null)
  const [loadError, setLoadError] = useState<Error | null>(null)
  const [plansError, setPlansError] = useState<Error | null>(null)
  const [request, setRequest] = useState(0)
  const [plansRequest, setPlansRequest] = useState(0)
  const [error, setError] = useState<Error | null>(null)
  const [pending, setPending] = useState<{
    body: Change
    addonOnly: boolean
    detail: string
    trigger?: HTMLElement | null
  } | null>(null)
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const url = `/api/v1/platform/tenants/${tenantId}/subscription`

  useEffect(() => {
    const controller = new AbortController()
    apiRequest<Plan[]>('/api/v1/platform/plans', { signal: controller.signal })
      .then((result) => { if (!controller.signal.aborted) setPlans(result) })
      .catch((err: Error) => { if (!controller.signal.aborted) setPlansError(err) })
    return () => controller.abort()
  }, [plansRequest])
  useEffect(() => {
    const controller = new AbortController()
    apiRequest<Subscription>(url, { signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) return
        setCurrent(result)
        setDraft(snapshotDraft(result))
      })
      .catch((err: Error) => { if (!controller.signal.aborted) setLoadError(err) })
    return () => controller.abort()
  }, [url, request])

  const changed = !!(current && draft && (
    draft.plan !== current.plan_code ||
    draft.seats !== (current.quotas.seats?.toString() ?? '') ||
    draft.expiry !== (current.renews_at?.slice(0, 10) ?? '') ||
    draft.portal.mode !== current.portal.mode ||
    (draft.portal.mode !== 'unlimited' &&
      (draft.portal.seats !== current.portal.seats || draft.portal.overage !== current.portal.overage))
  ))
  useEffect(() => {
    onRetainChange(changed || busy || pending !== null)
  }, [changed, busy, pending, onRetainChange])
  useEffect(() => {
    if (!changed && !busy) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [changed, busy])

  const isForbidden = (failure: Error) => failure instanceof ApiRequestError && failure.status === 403
  const saveError = (failure: Error) => {
    if (failure instanceof ApiRequestError) {
      if (failure.code === 'subscription.invalid_expiry') return t('tenantBilling.invalidExpiry')
      if (failure.code === 'portal.grant_invalid') return t('tenantBilling.invalidPortal')
      if (failure.code === 'tenant.not_editable') return t('tenantBilling.readOnly')
      if (failure.code === 'auth.forbidden') return t('tenantBilling.forbidden')
      if (failure.status === 404) return t('tenantBilling.saveTargetMissing')
    }
    return t('tenantBilling.saveRetry')
  }

  async function apply(body: Change, { addonOnly = false, confirmed = false, trigger }: {
    addonOnly?: boolean
    confirmed?: boolean
    trigger?: HTMLElement | null
  }) {
    if (!editable || busy) return
    setBusy(true)
    setError(null)
    setSaved(false)
    try {
      const result = await apiRequest<Subscription>(url, {
        method: 'POST',
        body: JSON.stringify({ ...body, confirm_overages: confirmed }),
      })
      setCurrent(result)
      if (!addonOnly) setDraft(snapshotDraft(result))
      setPending(null)
      setSaved(true)
      if (confirmed) requestAnimationFrame(() => {
        const focusTarget = trigger?.matches(':disabled') ? document.getElementById('tenant-subscription-title') : trigger
        focusTarget?.focus()
      })
      onSaved()
    } catch (err) {
      if (!confirmed && err instanceof ApiRequestError && err.code === 'subscription.confirm_overages') {
        setPending({ body, addonOnly, detail: err.message, trigger })
      } else {
        const failure = err instanceof Error ? err : new Error()
        if (confirmed) throw new Error(saveError(failure))
        setError(failure)
      }
    } finally {
      setBusy(false)
    }
  }

  if (!current || !draft) return (
    <section className="panel tenant-billing-panel">
      <h2>{t('tenantCompletion.subscriptionAndEntitlements')}</h2>
      {loadError ? (
        <div className="members-error" role="alert">
          <p>{isForbidden(loadError) ? t('tenantBilling.forbidden') : t('tenantBilling.loadFailed')}</p>
          {!isForbidden(loadError) && <button className="secondary-button" type="button" onClick={() => {
            setLoadError(null)
            setRequest((value) => value + 1)
          }}>{t('tenantUi.retry')}</button>}
        </div>
      ) : <p role="status">{t('tenantCompletion.loadingSubscription')}</p>}
    </section>
  )

  function replaceDraft(next: typeof draft) {
    setDraft(next)
    setError(null)
    setSaved(false)
  }

  const number = new Intl.NumberFormat(currentLocale())
  const date = new Intl.DateTimeFormat(currentLocale(), { dateStyle: 'medium', timeZone: 'UTC' })
  const planLabel = (code: string, name?: string) => {
    const key = `tenantBilling.planNames.${code}`
    const seededName = i18n.getFixedT('zh-CN', 'platform')(key)
    return name && name !== seededName ? name : t(key, { defaultValue: t('tenantBilling.unknownValue') })
  }
  const priceLabel = (price: string) => {
    const key = SEEDED_PRICE_KEYS.get(price)
    return key ? t(`tenantBilling.seededPrices.${key}`) : price
  }
  const currentPlan = plans?.find((item) => item.code === current.plan_code)
  const cycle = t(`tenantBilling.cycles.${current.billing_cycle}`, { defaultValue: t('tenantBilling.unknownValue') })
  const selectedAddons = Object.keys(current.addons)
  const comparison = plans?.map((item) => ({
    ...item, entitlements: item.versions.find((version) => version.version === item.latest_version)?.entitlements ?? {},
  }))
  const comparisonKeys = Array.from(new Set(comparison?.flatMap((item) => Object.keys(item.entitlements))))
  const entitlementLabel = (key: string) => t(`plans.entitlementNames.${key}`, { defaultValue: t('tenantBilling.unknownEntitlement') })
  const entitlement = (key: string, value: unknown) => {
    const { label, tone } = formatTenantEntitlement(t, key, value, number)
    return tone ? <span className="tenant-billing-badge" data-tone={tone}>{label}</span> : label
  }
  const portalFields = (portal: Portal) => ({
    portal_mode: portal.mode,
    ...(portal.mode !== 'unlimited' ? { portal_seats: portal.seats, portal_overage: portal.overage } : {}),
  })

  return (
    <div className="tenant-billing-stack">
      <section className="panel tenant-billing-panel" aria-labelledby="tenant-subscription-title">
        <header className="tenant-billing-heading">
          <h2 id="tenant-subscription-title" tabIndex={-1}>{t('tenantBilling.subscriptionTitle')}</h2>
          <span className="tenant-billing-badge" data-tone="good">{t('tenantBilling.planVersion', {
            plan: planLabel(current.plan_code, currentPlan?.name), version: number.format(current.plan_version),
          })}</span>
        </header>
        <dl className="tenant-billing-summary">
          <div><dt>{t('plans.cycle')}</dt><dd>{cycle}</dd></div>
          <div>
            <dt>{t('tenantCompletion.expiryDate')}</dt>
            <dd>{current.renews_at ? date.format(new Date(current.renews_at)) : t('tenantBilling.noExpiry')}</dd>
          </div>
          <div>
            <dt>{t('tenantCompletion.consoleSeats')}</dt>
            <dd>{current.quotas.seats == null ? t('tenantCompletion.unlimited') : number.format(current.quotas.seats)}</dd>
          </div>
          <div>
            <dt>{t('tenantCompletion.portalSeats')}</dt>
            <dd>
              {entitlement('portal_mode', current.portal.mode)}
              {current.portal.seats !== null && ` · ${number.format(current.portal.seats)}`}
            </dd>
          </div>
        </dl>
        {editable ? (
          <form className="tenant-subscription-form" onSubmit={(event) => {
            event.preventDefault()
            if (!changed || pending) return
            void apply({
              plan_code: draft.plan,
              seats: draft.seats === '' ? null : Number(draft.seats),
              ...(draft.expiry !== (current.renews_at?.slice(0, 10) ?? '') && {
                renews_at: draft.expiry ? `${draft.expiry}T23:59:59Z` : null,
              }),
              billing_cycle: current.billing_cycle,
              ...portalFields(draft.portal),
            }, { trigger: event.currentTarget.querySelector<HTMLButtonElement>('button[type=submit]') })
          }}>
            <fieldset disabled={busy}>
              <legend>{t('tenantBilling.contractSettings')}</legend>
              <div className="tenant-billing-grid">
                <label>
                  {t('tenantCompletion.plan')}
                  <select value={draft.plan} disabled={!plans?.length} onChange={(event) => replaceDraft({ ...draft, plan: event.target.value })}>
                    {!currentPlan && <option value={current.plan_code}>{planLabel(current.plan_code)}</option>}
                    {plans?.map((item) => <option key={item.code} value={item.code}>{planLabel(item.code, item.name)}</option>)}
                  </select>
                </label>
                <label>
                  {t('tenantCompletion.consoleSeats')}
                  <input required={current.quotas.seats != null} type="number" min={1} max={100000} value={draft.seats}
                    onChange={(event) => replaceDraft({ ...draft, seats: event.target.value })} />
                </label>
                <label>
                  {t('tenantCompletion.expiryDate')}
                  <input type="date" value={draft.expiry} onChange={(event) => replaceDraft({ ...draft, expiry: event.target.value })} />
                </label>
              </div>
            </fieldset>
            <fieldset disabled={busy}>
              <legend>{t('tenantBilling.portalSettings')}</legend>
              <div className="tenant-billing-grid">
                <label>
                  {t('tenantCompletion.portalBillingMode')}
                  <select value={draft.portal.mode} onChange={(event) => replaceDraft({
                    ...draft,
                    portal: { mode: event.target.value, seats: draft.portal.seats ?? 1, overage: draft.portal.overage ?? 'hard' },
                  })}>
                    <option value="named">{t('plans.portalModes.named')}</option>
                    <option value="active">{t('plans.portalModes.active')}</option>
                    <option value="unlimited">{t('plans.portalModes.unlimited')}</option>
                  </select>
                </label>
                {draft.portal.mode !== 'unlimited' && (
                  <>
                    <label>
                      {t('tenantCompletion.portalSeats')}
                      <input required type="number" min={1} max={10000000} value={draft.portal.seats ?? ''}
                        onChange={(event) => replaceDraft({ ...draft, portal: {
                          ...draft.portal, seats: event.target.value === '' ? null : Number(event.target.value),
                        } })} />
                    </label>
                    <label>
                      {t('tenantCompletion.overagePolicy')}
                      <select value={draft.portal.overage ?? 'hard'} onChange={(event) => replaceDraft({
                        ...draft, portal: { ...draft.portal, overage: event.target.value },
                      })}>
                        <option value="hard">{t('plans.portalOverages.hard')}</option>
                        <option value="grace_5">{t('plans.portalOverages.grace_5')}</option>
                        <option value="grace_10">{t('plans.portalOverages.grace_10')}</option>
                      </select>
                    </label>
                  </>
                )}
              </div>
            </fieldset>
            <div className="tenant-billing-actions">
              {changed && <span className="tenant-billing-badge" data-tone="warn" role="status">{t('tenantBilling.unsaved')}</span>}
              <button className="primary-button" type="submit" disabled={busy || !changed}>
                {t('tenantCompletion.applySubscriptionChange')}
              </button>
            </div>
          </form>
        ) : <p className="tenant-billing-muted">{t('tenantBilling.readOnly')}</p>}
      </section>

      <section className="panel tenant-billing-panel" aria-labelledby="tenant-addons-title">
        <header className="tenant-billing-heading">
          <h2 id="tenant-addons-title">{t('tenantBilling.addons')}</h2>
          {editable && <span className="tenant-billing-muted">{t('tenantBilling.immediate')}</span>}
        </header>
        <fieldset className="tenant-addon-grid" aria-labelledby="tenant-addons-title" disabled={busy || !editable}>
          {Object.entries(ADDONS).map(([code, label]) => (
            <label key={code}>
              <input type="checkbox" checked={selectedAddons.includes(code)} onChange={(event) => {
                const addons = event.target.checked
                  ? [...selectedAddons, code]
                  : selectedAddons.filter((item) => item !== code)
                void apply({
                  plan_code: current.plan_code,
                  version: current.plan_version,
                  seats: current.quotas.seats,
                  billing_cycle: current.billing_cycle,
                  addons,
                  ...portalFields(current.portal),
                }, { addonOnly: true, trigger: event.currentTarget })
              }} />
              {t(label)}
            </label>
          ))}
        </fieldset>
      </section>

      {busy && <p className="tenant-billing-feedback" role="status">{t('tenantBilling.saving')}</p>}
      {error && <p className="members-error tenant-billing-feedback" role="alert">{saveError(error)}</p>}
      {saved && <p className="tenant-success tenant-billing-feedback" role="status">{t('tenantCompletion.subscriptionUpdated')}</p>}
      {visible && pending && editable && (
        <ConfirmDialog
          title={t('tenantBilling.confirmOverages')}
          body={formatTenantOverages(t, pending.detail, number)}
          confirmLabel={t('tenantCompletion.confirmOveragesAndApply')}
          cancelLabel={t('tenantCompletion.cancel')}
          onConfirm={() => apply(pending.body, { addonOnly: pending.addonOnly, confirmed: true, trigger: pending.trigger })}
          onCancel={() => {
            setPending(null)
            requestAnimationFrame(() => pending.trigger?.focus())
          }}
        />
      )}

      <div className="tenant-billing-snapshot">
        <section className="panel tenant-billing-panel">
          <h2>{t('tenantCompletion.currentQuotas')}</h2>
          <dl className="tenant-billing-values">
            {Object.entries(current.quotas).map(([key, value]) => (
              <div key={key}>
                <dt>{tenantQuotaLabel(t, key)}</dt>
                <dd>{value === null ? t('tenantCompletion.unlimited') : number.format(value)}</dd>
              </div>
            ))}
          </dl>
        </section>
        <section className="panel tenant-billing-panel">
          <h2>{t('tenantCompletion.currentEntitlements')}</h2>
          <dl className="tenant-billing-values tenant-billing-entitlements">
            {Object.entries(current.entitlements).map(([key, value]) => (
              <div key={key}>
                <dt>{entitlementLabel(key)}</dt>
                <dd>{entitlement(key, value)}</dd>
              </div>
            ))}
          </dl>
        </section>
      </div>

      <section className="panel tenant-billing-panel" aria-labelledby="tenant-plan-comparison">
        <h2 id="tenant-plan-comparison">{t('tenantCompletion.planEntitlementComparison')}</h2>
        {plansError ? (
          <div className="members-error" role="alert">
            <p>{isForbidden(plansError) ? t('tenantBilling.forbidden') : t('tenantBilling.plansFailed')}</p>
            <button type="button" className="secondary-button" onClick={() => {
              setPlansError(null)
              setPlansRequest((value) => value + 1)
            }}>{t('tenantUi.retry')}</button>
          </div>
        ) : !comparison ? <p role="status">{t('tenantBilling.loadingPlans')}</p>
          : !comparisonKeys.length ? <p className="tenant-billing-muted">{t('tenantBilling.noPlanEntitlements')}</p>
            : (
              <div className="members-table-wrap tenant-comparison-wrap" role="region" aria-labelledby="tenant-plan-comparison" tabIndex={0}>
                <table className="members-table tenant-comparison">
                  <thead>
                    <tr>
                      <th scope="col">{t('tenantCompletion.entitlement')}</th>
                      {comparison.map((item) => (
                        <th scope="col" key={item.code} data-current={item.code === current.plan_code || undefined}>
                          {planLabel(item.code, item.name)}
                          {item.code === current.plan_code && (
                            <span className="tenant-billing-badge" data-tone="good">{t('tenantBilling.currentPlan')}</span>
                          )}
                          {item.price_text && <small className="tenant-billing-muted">{priceLabel(item.price_text)}</small>}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {comparisonKeys.map((key) => (
                      <tr key={key}>
                        <th scope="row">{entitlementLabel(key)}</th>
                        {comparison.map((item) => (
                          <td key={item.code} data-current={item.code === current.plan_code || undefined}>
                            {entitlement(key, item.entitlements[key])}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
      </section>
    </div>
  )
}
