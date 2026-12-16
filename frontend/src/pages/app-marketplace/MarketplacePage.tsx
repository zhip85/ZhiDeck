import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Package } from 'lucide-react'
import { Link, NavLink, useLocation, useSearchParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { ApiRequestError, apiRequest } from '../../api'
import type { TFunction } from 'i18next'
import { ConfirmDialog } from '../../components/ConfirmDialog'
import { formatDateTime } from '../../i18n/format'
import './marketplace.css'

import { MARKETPLACE } from './routes'
const INSTALLED = `${MARKETPLACE}/installed`
const tenantsUrl = '/api/v1/platform/tenants'
const pageSize = 20
const catalogUrl = '/api/v1/platform/marketplace'
const installableKeys = ['toa', 'devauto'] as const
type InstallableKey = typeof installableKeys[number]

type AppStatus = 'active' | 'offline' | 'unregistered'
type Catalog = {
  app_key: InstallableKey | 'wechat-official-account'
  name: string
  description: string
  status: AppStatus | 'coming_soon'
  category: 'operations' | 'automation' | 'channels'
  availability: 'installable' | 'offline' | 'coming_soon'
  release_version: string | null
}
const installChecks = ['portal', 'binding', 'metrics', 'configuration'] as const
type Check = typeof installChecks[number]

function installedPath(appKey: InstallableKey, tenant?: string) {
  const query = new URLSearchParams()
  if (appKey !== 'toa') query.set('app', appKey)
  if (tenant) query.set('tenant', tenant)
  return query.size ? `${INSTALLED}?${query}` : INSTALLED
}
type Tenant = { id: string; name: string; slug: string; timezone: string }
type Mount = {
  app_status: AppStatus
  enabled: boolean
  installed: boolean
  bound: boolean
  can_enable: boolean
  checks: Check[]
  row_version: number
  release_version: string | null
}
type Action = 'install' | 'enable' | 'disable' | 'uninstall' | 'retry_binding'
type Audit = {
  id: string; action: string; created_at: string; description: string
  actor: string | null; release_version: string | null
}

function errorMessage(error: unknown, t: TFunction<'platform'>) {
  if (error instanceof ApiRequestError) {
    return t(`marketplace.errors.${error.code.replaceAll('.', '_')}`, {
      defaultValue: t('marketplace.errors.request'),
    })
  }
  return t('marketplace.errors.request')
}

function useMarketplaceRead<T>(url: string) {
  const [result, setResult] = useState<{ url: string; data?: T; error?: Error }>()
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!url) return
    const controller = new AbortController()
    apiRequest<T>(url, { signal: controller.signal })
      .then((data) => { if (!controller.signal.aborted) setResult({ url, data }) })
      .catch((error: Error) => { if (!controller.signal.aborted) setResult({ url, error }) })
    return () => controller.abort()
  }, [url, attempt])
  return {
    data: result?.url === url ? result.data : undefined,
    error: result?.url === url ? result.error : undefined,
    reload: () => { setResult(undefined); setAttempt((value) => value + 1) },
  }
}

function LoadState({ error, reload }: { error?: Error; reload: () => void }) {
  const { t } = useTranslation('platform')
  return error
    ? <div className="marketplace-stack">
      <p className="form-error" role="alert">{errorMessage(error, t)}</p>
      <button className="secondary-button" type="button" onClick={reload}>{t('marketplace.retry')}</button>
    </div>
    : <p role="status">{t('marketplace.loading')}</p>
}

function AuditHistory({ endpoint, timezone, appKey }: { endpoint: string; timezone: string; appKey: InstallableKey }) {
  const { t } = useTranslation('platform')
  const [offset, setOffset] = useState(0)
  const request = useMarketplaceRead<{ items: Audit[]; total: number }>(`${endpoint}/audit?limit=${pageSize}&offset=${offset}`)
  return <section className="panel marketplace-stack">
    <h2>{t('marketplace.audit')}</h2>
    {!request.data ? <LoadState {...request} /> : request.data.items.length === 0
      ? <p>{t(appKey === 'toa' ? 'marketplace.noAudit' : 'marketplace.devauto.noAudit')}</p>
      : <ul className="marketplace-audit">{request.data.items.map((record) => (
        <li key={record.id}>
          <span>{t(`marketplace.${appKey === 'toa' ? '' : 'devauto.'}events.${record.action.replaceAll('.', '_')}`, { defaultValue: record.description || record.action })}</span>
          {(record.actor || record.release_version) && <span className="marketplace-audit-meta">{[record.actor, record.release_version].filter(Boolean).join(' · ')}</span>}
          <time dateTime={record.created_at}>{formatDateTime(record.created_at, timezone)}</time>
        </li>
      ))}</ul>}
    {request.data && (offset > 0 || request.data.total > pageSize) && <div className="marketplace-actions">
      <button className="secondary-button" disabled={offset === 0} type="button" onClick={() => setOffset(offset - pageSize)}>{t('marketplace.previous')}</button>
      <button className="secondary-button" disabled={offset + pageSize >= request.data.total} type="button" onClick={() => setOffset(offset + pageSize)}>{t('marketplace.next')}</button>
    </div>}
  </section>
}

function TenantMount({ tenant, appKey, installing, onBusy }: {
  tenant: Tenant; appKey: InstallableKey; installing: boolean; onBusy: (busy: boolean) => void
}) {
  const { t } = useTranslation('platform')
  const devauto = appKey === 'devauto'
  const namespace = devauto ? 'marketplace.devauto' : 'marketplace'
  const endpoint = `${tenantsUrl}/${tenant.id}/app-management/${appKey}/marketplace`
  const install = `${MARKETPLACE}/${appKey}/install?tenant=${tenant.id}`
  const installed = installedPath(appKey, tenant.id)
  const request = useMarketplaceRead<Mount>(endpoint)
  const [saved, setSaved] = useState<Mount>()
  const [action, setAction] = useState<Action>()
  const [confirmation, setConfirmation] = useState<'disable' | 'uninstall'>()
  const [authorized, setAuthorized] = useState(false)
  const [step, setStep] = useState<'tenant' | 'authorization' | 'configuration' | 'complete'>('tenant')
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const mount = saved ?? request.data
  const stepHeading = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    if (installing && step !== 'tenant') stepHeading.current?.focus()
  }, [installing, step])

  async function write(operation: Action) {
    if (!mount || action) return
    setError('')
    setSuccess('')
    setAction(operation)
    onBusy(true)
    try {
      const result = await apiRequest<Mount>(endpoint, {
        method: 'POST',
        body: JSON.stringify({ action: operation, row_version: mount.row_version, authorize: operation === 'install' && authorized }),
      })
      setSaved(result)
      if (operation === 'install') {
        if (!installChecks.every((check) => result.checks?.includes(check))) {
          setError(t('marketplace.errors.verification_incomplete'))
          return
        }
        setStep('complete')
      }
      setSuccess(t(`${namespace}.success.${operation}`))
      setConfirmation(undefined)
    } catch (failure) {
      const message = errorMessage(failure, t)
      if (operation === 'disable' || operation === 'uninstall') throw new Error(message)
      setError(message)
    } finally {
      setAction(undefined)
      onBusy(false)
    }
  }

  if (!mount) return <section className="panel"><LoadState {...request} /></section>
  const active = mount.app_status !== 'offline'
  const canInstall = active && mount.can_enable
  const state = mount.installed ? (mount.enabled ? 'enabled' : active ? 'disabled' : 'offline') : 'notInstalled'

  return <>
    <section className="panel marketplace-stack">
      <h2 ref={stepHeading} tabIndex={installing ? -1 : undefined}>{installing ? t(`marketplace.steps.${step}`) : t(devauto ? 'marketplace.devauto.name' : 'marketplace.toa')}</h2>
      {!installing && <dl className="marketplace-facts">
        <div><dt>{t('marketplace.status')}</dt><dd>{t(`marketplace.${state}`)}</dd></div>
        <div><dt>{t('marketplace.version')}</dt><dd>{mount.release_version || t('marketplace.noVersion')}</dd></div>
        {mount.installed && <div><dt>{t(`${namespace}.binding`)}</dt><dd>{t(mount.bound ? 'marketplace.bound' : 'marketplace.unbound')}</dd></div>}
      </dl>}
      {error && <div className="marketplace-stack">
        <p role="alert" className="form-error">{error}</p>
        <button className="secondary-button" type="button" onClick={() => {
          setError('')
          setSaved(undefined)
          request.reload()
        }}>{t('marketplace.refresh')}</button>
      </div>}
      {success && <p role="status">{success}</p>}
      {action && <p role="status">{t('marketplace.working')}</p>}
      {!canInstall && !mount.installed && <p>{t(!active ? 'marketplace.offline' : devauto && installing ? 'marketplace.devauto.tenantUnavailable' : 'marketplace.tenantUnavailable')}</p>}
      {installing ? <>
        {step === 'complete' && <>
          <ul className="marketplace-checks">
            {mount.checks.map((check) => (
              <li key={check}>{t(`${namespace}.checks.${check}`)}</li>
            ))}
          </ul>
          <div className="marketplace-actions">
            <Link className="primary-button" to={installed}>{t('marketplace.installed')}</Link>
            {devauto && <Link className="secondary-button" to={`/platform/tenants/${tenant.id}?tab=app-management`}>{t('marketplace.devauto.openConfiguration')}</Link>}
          </div>
        </>}
        {mount.installed && step !== 'complete' && <>
          <p>{t(`${namespace}.alreadyInstalled`)}</p>
          <Link className="secondary-button" to={installed}>{t('marketplace.installed')}</Link>
        </>}
        {!mount.installed && canInstall && <>
          {step === 'tenant' && <button className="primary-button" type="button" onClick={() => setStep('authorization')}>{t('marketplace.next')}</button>}
          {step === 'authorization' && <>
            <label className="marketplace-check">
              <input type="checkbox" checked={authorized} onChange={(event) => setAuthorized(event.target.checked)} />
              {t(`${namespace}.authorize`, { tenant: tenant.name })}
            </label>
            <div className="marketplace-actions">
              <button className="secondary-button" type="button" onClick={() => setStep('tenant')}>{t('marketplace.previous')}</button>
              <button className="primary-button" disabled={!authorized} type="button" onClick={() => setStep('configuration')}>{t('marketplace.next')}</button>
            </div>
          </>}
          {step === 'configuration' && <>
            <p>{t(`${namespace}.configure`, { tenant: tenant.name })}</p>
            <div className="marketplace-actions">
              <button className="secondary-button" disabled={!!action} type="button" onClick={() => setStep('authorization')}>{t('marketplace.previous')}</button>
              <button className="primary-button" disabled={!!action || !authorized} type="button" onClick={() => void write('install')}>{t('marketplace.verifyInstall')}</button>
            </div>
          </>}
        </>}
      </> : <div className="marketplace-actions">
        {!mount.installed && canInstall && <Link className="primary-button" to={install}>{t(`${namespace}.install`)}</Link>}
        {mount.installed && <>
          {mount.enabled && <button className="secondary-button" disabled={!!action} type="button" onClick={() => setConfirmation('disable')}>{t('marketplace.disable')}</button>}
          {!devauto && mount.enabled && !mount.bound && canInstall && <button className="primary-button" disabled={!!action} type="button" onClick={() => void write('retry_binding')}>{t('marketplace.retryBinding')}</button>}
          {!mount.enabled && canInstall && <button className="primary-button" disabled={!!action} type="button" onClick={() => void write('enable')}>{t('marketplace.enable')}</button>}
          <button className="danger-button" disabled={!!action} type="button" onClick={() => setConfirmation('uninstall')}>{t('marketplace.uninstall')}</button>
        </>}
      </div>}
    </section>
    {!installing && <AuditHistory key={mount.row_version} endpoint={endpoint} timezone={tenant.timezone} appKey={appKey} />}
    {confirmation && <ConfirmDialog
      title={t(`marketplace.${confirmation}`)}
      body={t(`${namespace}.confirm.${confirmation}`, { tenant: tenant.name })}
      confirmLabel={t(`marketplace.${confirmation}`)}
      onConfirm={() => write(confirmation)}
      onCancel={() => setConfirmation(undefined)}
      danger
    />}
  </>
}

function TenantSelection({ appKey, installing }: { appKey: InstallableKey; installing: boolean }) {
  const { t } = useTranslation('platform')
  const [params, setParams] = useSearchParams()
  const request = useMarketplaceRead<Tenant[]>(tenantsUrl)
  const [filter, setFilter] = useState('')
  const [busy, setBusy] = useState(false)
  const chosen = params.get('tenant')
  function chooseTenant(id: string) {
    const next = new URLSearchParams(params)
    if (id) next.set('tenant', id)
    else next.delete('tenant')
    setParams(next)
  }
  const tenants = request.data?.filter((item) => `${item.name} ${item.slug}`.toLowerCase().includes(filter.trim().toLowerCase()))
  const tenant = request.data?.find((item) => item.id === chosen)

  if (!request.data) return <section className="panel"><LoadState {...request} /></section>
  return <>
    <section className="panel marketplace-stack">
      <h2>{t('marketplace.tenant')}</h2>
      <div className="marketplace-tenant-fields">
        {!installing && <label>{t('marketplace.app')}
          <select disabled={busy} value={appKey} onChange={(event) => {
            const next = new URLSearchParams(params)
            if (event.target.value === 'toa') next.delete('app')
            else next.set('app', event.target.value)
            setParams(next)
          }}>
            <option value="toa">ToA</option>
            <option value="devauto">DevAuto</option>
          </select>
        </label>}
        <label>{t('marketplace.findTenant')}
          <input type="search" disabled={busy} value={filter} onChange={(event) => setFilter(event.target.value)} />
        </label>
        <label>{t('marketplace.targetTenant')}
          <select disabled={busy} value={chosen ?? ''} onChange={(event) => chooseTenant(event.target.value)}>
            <option value="">{t('marketplace.chooseTenant')}</option>
            {tenant && !tenants?.includes(tenant) && <option value={tenant.id}>{tenant.name} ({tenant.slug})</option>}
            {chosen && !tenant && <option value={chosen} disabled>{t('marketplace.tenantUnavailable')}</option>}
            {tenants?.map((item) => <option key={item.id} value={item.id}>{item.name} ({item.slug})</option>)}
          </select>
        </label>
      </div>
      {tenants?.length === 0 && <>
        <p role="status">{t('marketplace.noTenants')}</p>
        {filter && <button className="secondary-button" type="button" onClick={() => setFilter('')}>{t('marketplace.clearSearch')}</button>}
      </>}
    </section>
    {tenant && <TenantMount key={`${tenant.id}:${appKey}:${installing}`} tenant={tenant} appKey={appKey} installing={installing} onBusy={setBusy} />}
  </>
}

function AppCard({ app, details }: { app: Catalog; details?: boolean }) {
  const { t } = useTranslation('platform')
  const namespace = app.app_key === 'toa' ? 'marketplace' : app.app_key === 'devauto'
    ? 'marketplace.devauto' : 'marketplace.wechat'
  const name = app.app_key === 'wechat-official-account' ? t('marketplace.wechat.name') : app.name
  const path = `${MARKETPLACE}/${app.app_key}`
  return <section className="panel marketplace-stack marketplace-card">
    {!details && <h2><Package aria-hidden="true" size={20} />{name}</h2>}
    <p>{app.description || t(`${namespace}.description`)}</p>
    <dl className="marketplace-facts">
      <div><dt>{t('marketplace.category')}</dt><dd>{t(`marketplace.categories.${app.category}`)}</dd></div>
      <div><dt>{t('marketplace.version')}</dt><dd>{app.release_version || t('marketplace.noVersion')}</dd></div>
      <div><dt>{t('marketplace.status')}</dt><dd>{t(`marketplace.registry.${app.status}`)}</dd></div>
    </dl>
    {details && <>
      <h3>{t('marketplace.permissions')}</h3>
      <ul className="marketplace-checks">
        <li>{t(`${namespace}.platformPermission`)}</li>
        {app.availability !== 'coming_soon' && <li>{t(`${namespace}.tenantPermission`)}</li>}
      </ul>
      <h3>{t('marketplace.configuration')}</h3>
      <ul className="marketplace-checks">
        <li>{t(`${namespace}.bindingRequirement`)}</li>
        {app.availability !== 'coming_soon' && <li>{t(`${namespace}.metricsRequirement`)}</li>}
      </ul>
    </>}
    <div className="marketplace-actions">
      {app.availability === 'installable' && <Link className={details ? 'primary-button' : 'secondary-button'} to={path + '/install'}>{t(`${namespace}.install`)}</Link>}
      {!details && <Link className="secondary-button" to={path} aria-label={t('marketplace.appDetails', { app: name })}>{t('marketplace.details')}</Link>}
      {details && app.availability === 'coming_soon' && <p>{t('marketplace.wechat.unavailable')}</p>}
    </div>
  </section>
}

function CatalogPage() {
  const request = useMarketplaceRead<Catalog[]>(catalogUrl)
  if (!request.data) return <section className="panel"><LoadState {...request} /></section>
  return <div className="marketplace-catalog">
    {request.data.map((app) => <AppCard key={app.app_key} app={app} />)}
  </div>
}

function AppPage({ appKey, installing }: { appKey: string; installing: boolean }) {
  const { t } = useTranslation('platform')
  const request = useMarketplaceRead<Catalog>(`${catalogUrl}/${encodeURIComponent(appKey)}`)
  const app = request.data
  const supported = appKey === 'toa' || appKey === 'devauto'
  const canInstall = installing && supported && app?.availability === 'installable'
  const appName = app?.app_key === 'wechat-official-account' ? t('marketplace.wechat.name') : app?.name
  return <>
    <Link className="back-link" to={installing ? `${MARKETPLACE}/${encodeURIComponent(appKey)}` : MARKETPLACE}>
      <ArrowLeft size={14} aria-hidden="true" />{t(installing ? 'marketplace.details' : 'marketplace.title')}
    </Link>
    <header className="page-heading">
      <div><h1>{canInstall ? t(appKey === 'toa' ? 'marketplace.install' : 'marketplace.devauto.install') : appName || t('marketplace.details')}</h1>
        {canInstall && <p>{t(appKey === 'toa' ? 'marketplace.intro.install' : 'marketplace.devauto.installIntro')}</p>}
      </div>
    </header>
    {!app ? <section className="panel"><LoadState {...request} /></section>
      : canInstall ? <TenantSelection key={appKey} appKey={appKey} installing />
      : <AppCard app={app} details />}
  </>
}

export function MarketplacePage() {
  const { t } = useTranslation('platform')
  const { pathname } = useLocation()
  const [params] = useSearchParams()
  const [appKey, action] = pathname.slice(MARKETPLACE.length).split('/').filter(Boolean)
  const installed = appKey === 'installed'
  return <section className="settings-page marketplace-page">
    {appKey && !installed ? <AppPage appKey={appKey} installing={action === 'install'} /> : <>
      <header className="page-heading">
        <div><h1>{t(installed ? 'marketplace.installed' : 'marketplace.title')}</h1><p>{t(installed ? 'marketplace.intro.installed' : 'marketplace.intro.title')}</p></div>
      </header>
      <nav className="marketplace-nav" aria-label={t('marketplace.title')}>
        <NavLink end to={MARKETPLACE}>{t('marketplace.catalog')}</NavLink>
        <NavLink to={INSTALLED}>{t('marketplace.installed')}</NavLink>
      </nav>
      {installed ? <TenantSelection appKey={params.get('app') === 'devauto' ? 'devauto' : 'toa'} installing={false} /> : <CatalogPage />}
    </>}
  </section>
}
