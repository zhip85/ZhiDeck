import { useTranslation } from 'react-i18next'
import { useEffect, useState } from 'react'
import { apiRequest, ApiRequestError } from '../../api'
type Portal = {
  mode: string
  seats: number | null
  overage: string | null
}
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
  versions: {
    version: number
    entitlements: Record<string, unknown>
    quotas: Record<string, number | null>
  }[]
}
export function TenantSubscriptionPanel({ tenantId, onSaved }: { tenantId: string; onSaved: () => void }) {
  const { t } = useTranslation('platform')
  function shown(value: unknown, key: string) {
    if (key === 'portal_mode') return t(`plans.portalModes.${value}`)
    if (key === 'portal_overage' && value) return t(`plans.portalOverages.${value}`)
    return value === true ? '✓' : value === false || value == null ? '—' : String(value)
  }
  const [plans, setPlans] = useState<Plan[]>([])
  const [addons, setAddons] = useState<string[]>([])
  const [current, setCurrent] = useState<Subscription | null>(null)
  const [plan, setPlan] = useState('standard')
  const [seats, setSeats] = useState(1)
  const [expiry, setExpiry] = useState('')
  const [error, setError] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const [pending, setPending] = useState<Record<string, unknown> | null>(null)
  const [pendingAddonOnly, setPendingAddonOnly] = useState(false)
  const [portal, setPortal] = useState<Portal>({ mode: 'named', seats: 1, overage: 'hard' })
  const url = `/api/v1/platform/tenants/${tenantId}/subscription`
  useEffect(() => {
    let active = true
    apiRequest<Plan[]>('/api/v1/platform/plans')
      .then((result) => {
        if (active) setPlans(result)
      })
      .catch((err: Error) => {
        if (active) setError(err.message)
      })
    apiRequest<Subscription>(url)
      .then((result) => {
        if (!active) return
        setCurrent(result)
        setPortal(result.portal)
        setAddons(Object.keys(result.addons))
        setPlan(result.plan_code)
        setSeats(result.quotas.seats ?? 1)
        setExpiry(result.renews_at?.slice(0, 10) ?? '')
      })
      .catch((err: Error) => {
        if (active) setError(err.message)
      })
    return () => {
      active = false
    }
  }, [url])
  async function apply(confirmed = false, selected = addons, addonOnly = false) {
    if (!current) return
    setBusy(true)
    setError('')
    setSaved(false)
    const onlyAddons = confirmed && pending ? pendingAddonOnly : addonOnly
    const grant = addonOnly ? current.portal : portal
    const body =
      confirmed && pending
        ? pending
        : {
            plan_code: addonOnly ? current.plan_code : plan,
            ...(addonOnly ? { version: current.plan_version } : {}),
            seats: addonOnly ? current.quotas.seats : seats,
            addons: selected,
            billing_cycle: current.billing_cycle,
            renews_at: addonOnly ? current.renews_at : expiry ? `${expiry}T23:59:59Z` : null,
            portal_mode: grant.mode,
            ...(grant.mode !== 'unlimited' ? { portal_seats: grant.seats, portal_overage: grant.overage } : {}),
          }
    try {
      const result = await apiRequest<Subscription>(url, {
        method: 'POST',
        body: JSON.stringify({ ...body, confirm_overages: confirmed }),
      })
      setCurrent(result)
      if (!onlyAddons) setPortal(result.portal)
      setAddons(Object.keys(result.addons))
      if (!onlyAddons) setExpiry(result.renews_at?.slice(0, 10) ?? '')
      setConfirmation('')
      setPending(null)
      setSaved(true)
      onSaved()
    } catch (err) {
      if (err instanceof ApiRequestError && err.code === 'subscription.confirm_overages') {
        setConfirmation(err.message)
        setPending(body)
        setPendingAddonOnly(addonOnly)
      } else {
        setError(err instanceof Error ? err.message : t('tenantCompletion.saveFailed'))
        setAddons(Object.keys(current.addons))
      }
    } finally {
      setBusy(false)
    }
  }
  const changed =
    current &&
    (plan !== current.plan_code ||
      seats !== current.quotas.seats ||
      expiry !== (current.renews_at?.slice(0, 10) ?? '') ||
      portal.mode !== current.portal.mode ||
      (portal.mode !== 'unlimited' &&
        (portal.seats !== current.portal.seats || portal.overage !== current.portal.overage)) ||
      [...addons].sort().join() !== Object.keys(current.addons).sort().join())
  return (
    <section className="panel">
      <h2>{t('tenantCompletion.subscriptionAndEntitlements')}</h2>
      {error && (
        <p className="members-error" role="alert">
          {error}
        </p>
      )}
      {saved && <p role="status">{t('tenantCompletion.subscriptionUpdated')}</p>}
      {!current && !error && <p>{t('tenantCompletion.loadingSubscription')}</p>}
      {current && (
        <>
          <form
            onSubmit={(event) => {
              event.preventDefault()
              void apply()
            }}
          >
            <div className="tenant-create-form">
              <label>
                {t('tenantCompletion.plan')}
                <select
                  value={plan}
                  onChange={(event) => {
                    setPlan(event.target.value)
                    setConfirmation('')
                  }}
                >
                  <option value="standard">{t('tenantCompletion.standard')}</option>
                  <option value="professional">{t('tenantCompletion.professional')}</option>
                  <option value="enterprise">{t('tenantCompletion.enterprise')}</option>
                </select>
              </label>
              <label>
                {t('tenantCompletion.consoleSeats')}
                <input
                  required
                  type="number"
                  min={1}
                  max={100000}
                  value={seats}
                  onChange={(event) => {
                    setSeats(Number(event.target.value))
                    setConfirmation('')
                  }}
                />
              </label>
              <label>
                {t('tenantCompletion.expiryDate')}
                <input
                  type="date"
                  value={expiry}
                  onChange={(event) => {
                    setExpiry(event.target.value)
                    setConfirmation('')
                  }}
                />
              </label>
            </div>
            <fieldset disabled={busy}>
              <legend>{t('tenantCompletion.overridesAndAddOnsApplyImmediately')}</legend>
              {[
                ['extra_points', t('tenantCompletion.additional1MillionPoints')],
                ['custom_domain', t('tenantCompletion.customDomainEntitlement')],
                ['byok', t('tenantCompletion.customerOwnedModelKeyEntitlement')],
                ['dynamic_team', t('tenantCompletion.betaDynamicTeams')],
              ].map(([code, label]) => (
                <label key={code}>
                  <input
                    type="checkbox"
                    checked={addons.includes(code)}
                    onChange={(event) => {
                      const next = event.target.checked ? [...addons, code] : addons.filter((item) => item !== code)
                      setAddons(next)
                      setConfirmation('')
                      void apply(false, next, true)
                    }}
                  />
                  {label}
                </label>
              ))}
            </fieldset>
            <button type="submit" disabled={busy || !changed}>
              {t('tenantCompletion.applySubscriptionChange')}
            </button>
            <fieldset disabled={busy}>
              <legend>{t('tenantCompletion.aiPortalSeatsCountedSeparatelyFromConsoleSeats')}</legend>
              <label>
                {t('tenantCompletion.portalBillingMode')}
                <select
                  value={portal.mode}
                  onChange={(event) => {
                    setPortal({ mode: event.target.value, seats: portal.seats ?? 1, overage: portal.overage ?? 'hard' })
                    setConfirmation('')
                  }}
                >
                  <option value="named">{t('tenantCompletion.namedUsers')}</option>
                  <option value="active">{t('tenantCompletion.monthlyActiveUsers')}</option>
                  <option value="unlimited">{t('tenantCompletion.unlimitedUsers')}</option>
                </select>
              </label>
              {portal.mode !== 'unlimited' && (
                <>
                  <label>
                    {t('tenantCompletion.portalSeats')}
                    <input
                      required
                      min={1}
                      max={10000000}
                      type="number"
                      value={portal.seats ?? 1}
                      onChange={(event) => {
                        setPortal({ ...portal, seats: Number(event.target.value) })
                        setConfirmation('')
                      }}
                    />
                  </label>
                  <label>
                    {t('tenantCompletion.overagePolicy')}
                    <select
                      value={portal.overage ?? 'hard'}
                      onChange={(event) => {
                        setPortal({ ...portal, overage: event.target.value })
                        setConfirmation('')
                      }}
                    >
                      <option value="hard">{t('tenantCompletion.hardLimit')}</option>
                      <option value="grace_5">{t('tenantCompletion.5Grace')}</option>
                      <option value="grace_10">{t('tenantCompletion.10Grace')}</option>
                    </select>
                  </label>
                </>
              )}
            </fieldset>
          </form>
          {confirmation && (
            <div role="alert">
              <p>{confirmation}</p>
              <button type="button" disabled={busy} onClick={() => void apply(true)}>
                {t('tenantCompletion.confirmOveragesAndApply')}
              </button>
              <button
                type="button"
                onClick={() => {
                  setConfirmation('')
                  setPending(null)
                  setAddons(Object.keys(current.addons))
                }}
              >
                {t('tenantCompletion.cancel')}
              </button>
            </div>
          )}
          <h3>{t('tenantCompletion.currentQuotas')}</h3>
          <table className="members-table">
            <thead>
              <tr>
                <th>{t('tenantCompletion.item')}</th>
                <th>{t('tenantCompletion.limit')}</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(current.quotas).map(([key, value]) => (
                <tr key={key}>
                  <td>{t(`plans.quotaNames.${key}`, { defaultValue: key })}</td>
                  <td>{value ?? t('tenantCompletion.unlimited')}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <h3>{t('tenantCompletion.currentEntitlements')}</h3>
          <dl>
            {Object.entries(current.entitlements).map(([key, value]) => (
              <div key={key}>
                <dt>{t(`plans.entitlementNames.${key}`, { defaultValue: key })}</dt>
                <dd>{shown(value, key)}</dd>
              </div>
            ))}
          </dl>
          <h3>{t('tenantCompletion.planEntitlementComparison')}</h3>
          <table className="members-table">
            <thead>
              <tr>
                <th>{t('tenantCompletion.entitlement')}</th>
                {plans.map((item) => (
                  <th key={item.code} aria-current={item.code === current.plan_code ? 'true' : undefined}>
                    {item.name}
                    {item.code === current.plan_code ? t('tenantCompletion.current') : ''}
                    <br />
                    {item.price_text}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {Array.from(
                new Set(
                  plans.flatMap((item) =>
                    Object.keys(
                      item.versions.find((version) => version.version === item.latest_version)?.entitlements ?? {},
                    ),
                  ),
                ),
              ).map((key) => (
                <tr key={key}>
                  <th>{t(`plans.entitlementNames.${key}`, { defaultValue: key })}</th>
                  {plans.map((item) => (
                    <td key={item.code}>
                      {shown(
                        item.versions.find((version) => version.version === item.latest_version)?.entitlements[key] ??
                          '—',
                        key,
                      )}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          <p>{t('tenantCompletion.exceptionsAreSavedInTheSubscriptionSnapshotAndAuditedCustomDomainAndCu')}</p>
        </>
      )}
    </section>
  )
}
