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
const DETAILS = `${MARKETPLACE}/toa`
const INSTALL = `${DETAILS}/install`
const INSTALLED = `${MARKETPLACE}/installed`
const tenantsUrl = '/api/v1/platform/tenants'
const pageSize = 20

type AppStatus = 'active' | 'offline' | 'unregistered'
type Catalog = { name: string; description: string; status: AppStatus; release_version: string | null }
type Tenant = { id: string; name: string; slug: string; timezone: string }
type Mount = {
  app_status: AppStatus
  enabled: boolean
  installed: boolean
  bound: boolean
  can_enable: boolean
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

function AuditHistory({ endpoint, timezone }: { endpoint: string; timezone: string }) {
  const { t } = useTranslation('platform')
  const [offset, setOffset] = useState(0)
  const request = useMarketplaceRead<{ items: Audit[]; total: number }>(`${endpoint}/audit?limit=${pageSize}&offset=${offset}`)
  return <section className="panel marketplace-stack">
    <h2>{t('marketplace.audit')}</h2>
    {!request.data ? <LoadState {...request} /> : request.data.items.length === 0
      ? <p>{t('marketplace.noAudit')}</p>
      : <ul className="marketplace-audit">{request.data.items.map((record) => (
        <li key={record.id}>
          <span>{t(`marketplace.events.${record.action.replaceAll('.', '_')}`, { defaultValue: record.description || record.action })}</span>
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

function TenantMount({ tenant, installing, onBusy }: {
  tenant: Tenant; installing: boolean; onBusy: (busy: boolean) => void
}) {
  const { t } = useTranslation('platform')
  const endpoint = `${tenantsUrl}/${tenant.id}/app-management/toa/marketplace`
  const request = useMarketplaceRead<Mount>(endpoint)
  const [saved, setSaved] = useState<Mount>()
  const [action, setAction] = useState<Action>()
  const [confirmation, setConfirmation] = useState<'disable' | 'uninstall'>()
  const [authorized, setAuthorized] = useState(false)
  const [step, setStep] = useState<'tenant' | 'authorization' | 'configuration' | 'complete'>('tenant')
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const mount = saved ?? request.data
  const query = `?tenant=${tenant.id}`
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
      setSaved(await apiRequest<Mount>(endpoint, {
        method: 'POST',
        body: JSON.stringify({ action: operation, row_version: mount.row_version, authorize: operation === 'install' && authorized }),
      }))
      if (operation === 'install') setStep('complete')
      setSuccess(t(`marketplace.success.${operation}`))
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
      <h2 ref={stepHeading} tabIndex={installing ? -1 : undefined}>{installing ? t(`marketplace.steps.${step}`) : t('marketplace.toa')}</h2>
      {!installing && <dl className="marketplace-facts">
        <div><dt>{t('marketplace.status')}</dt><dd>{t(`marketplace.${state}`)}</dd></div>
        <div><dt>{t('marketplace.version')}</dt><dd>{mount.release_version || t('marketplace.noVersion')}</dd></div>
        {mount.installed && <div><dt>{t('marketplace.binding')}</dt><dd>{t(mount.bound ? 'marketplace.bound' : 'marketplace.unbound')}</dd></div>}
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
      {!canInstall && !mount.installed && <p>{t(active ? 'marketplace.tenantUnavailable' : 'marketplace.offline')}</p>}
      {installing ? <>
        {step === 'complete' && <>
          <ul className="marketplace-checks">
            {(['portal', 'binding', 'metrics', 'configuration'] as const).map((check) => (
              <li key={check}>{t(`marketplace.checks.${check}`)}</li>
            ))}
          </ul>
          <Link className="primary-button" to={INSTALLED + query}>{t('marketplace.installed')}</Link>
        </>}
        {mount.installed && step !== 'complete' && <>
          <p>{t('marketplace.alreadyInstalled')}</p>
          <Link className="secondary-button" to={INSTALLED + query}>{t('marketplace.installed')}</Link>
        </>}
        {!mount.installed && canInstall && <>
          {step === 'tenant' && <button className="primary-button" type="button" onClick={() => setStep('authorization')}>{t('marketplace.next')}</button>}
          {step === 'authorization' && <>
            <label className="marketplace-check">
              <input type="checkbox" checked={authorized} onChange={(event) => setAuthorized(event.target.checked)} />
              {t('marketplace.authorize', { tenant: tenant.name })}
            </label>
            <div className="marketplace-actions">
              <button className="secondary-button" type="button" onClick={() => setStep('tenant')}>{t('marketplace.previous')}</button>
              <button className="primary-button" disabled={!authorized} type="button" onClick={() => setStep('configuration')}>{t('marketplace.next')}</button>
            </div>
          </>}
          {step === 'configuration' && <>
            <p>{t('marketplace.configure', { tenant: tenant.name })}</p>
            <div className="marketplace-actions">
              <button className="secondary-button" disabled={!!action} type="button" onClick={() => setStep('authorization')}>{t('marketplace.previous')}</button>
              <button className="primary-button" disabled={!!action || !authorized} type="button" onClick={() => void write('install')}>{t('marketplace.verifyInstall')}</button>
            </div>
          </>}
        </>}
      </> : <div className="marketplace-actions">
        {!mount.installed && canInstall && <Link className="primary-button" to={INSTALL + query}>{t('marketplace.install')}</Link>}
        {mount.installed && <>
          {mount.enabled && <button className="secondary-button" disabled={!!action} type="button" onClick={() => setConfirmation('disable')}>{t('marketplace.disable')}</button>}
          {mount.enabled && !mount.bound && canInstall && <button className="primary-button" disabled={!!action} type="button" onClick={() => void write('retry_binding')}>{t('marketplace.retryBinding')}</button>}
          {!mount.enabled && canInstall && <button className="primary-button" disabled={!!action} type="button" onClick={() => void write('enable')}>{t('marketplace.enable')}</button>}
          <button className="danger-button" disabled={!!action} type="button" onClick={() => setConfirmation('uninstall')}>{t('marketplace.uninstall')}</button>
        </>}
      </div>}
    </section>
    {!installing && <AuditHistory key={mount.row_version} endpoint={endpoint} timezone={tenant.timezone} />}
    {confirmation && <ConfirmDialog
      title={t(`marketplace.${confirmation}`)}
      body={t(`marketplace.confirm.${confirmation}`, { tenant: tenant.name })}
      confirmLabel={t(`marketplace.${confirmation}`)}
      onConfirm={() => write(confirmation)}
      onCancel={() => setConfirmation(undefined)}
      danger
    />}
  </>
}

function TenantSelection({ installing }: { installing: boolean }) {
  const { t } = useTranslation('platform')
  const [params, setParams] = useSearchParams()
  const request = useMarketplaceRead<Tenant[]>(tenantsUrl)
  const [filter, setFilter] = useState('')
  const [busy, setBusy] = useState(false)
  const chosen = params.get('tenant')
  const tenants = request.data?.filter((item) => `${item.name} ${item.slug}`.toLowerCase().includes(filter.trim().toLowerCase()))
  const tenant = request.data?.find((item) => item.id === chosen)

  if (!request.data) return <section className="panel"><LoadState {...request} /></section>
  return <>
    <section className="panel marketplace-stack">
      <h2>{t('marketplace.tenant')}</h2>
      <div className="marketplace-tenant-fields">
        <label>{t('marketplace.findTenant')}
          <input type="search" disabled={busy} value={filter} onChange={(event) => setFilter(event.target.value)} />
        </label>
        <label>{t('marketplace.targetTenant')}
          <select disabled={busy} value={chosen ?? ''} onChange={(event) => setParams(event.target.value ? { tenant: event.target.value } : {})}>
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
    {tenant && <TenantMount key={`${tenant.id}:${installing}`} tenant={tenant} installing={installing} onBusy={setBusy} />}
  </>
}

function CatalogPage({ details }: { details: boolean }) {
  const { t } = useTranslation('platform')
  const request = useMarketplaceRead<Catalog>('/api/v1/platform/marketplace/toa')
  const app = request.data
  if (!app) return <section className="panel"><LoadState {...request} /></section>
  return <section className={`panel marketplace-stack${details ? '' : ' marketplace-card'}`}>
    {!details && <h2><Package aria-hidden="true" size={20} />{app.name}</h2>}
    <p>{app.description || t('marketplace.description')}</p>
    <dl className="marketplace-facts">
      <div><dt>{t('marketplace.category')}</dt><dd>{t('marketplace.operations')}</dd></div>
      <div><dt>{t('marketplace.version')}</dt><dd>{app.release_version || t('marketplace.noVersion')}</dd></div>
      <div><dt>{t('marketplace.status')}</dt><dd>{t(`marketplace.registry.${app.status}`)}</dd></div>
    </dl>
    {details && <>
      <h3>{t('marketplace.permissions')}</h3>
      <ul className="marketplace-checks">
        <li>{t('marketplace.platformPermission')}</li>
        <li>{t('marketplace.tenantPermission')}</li>
      </ul>
      <h3>{t('marketplace.configuration')}</h3>
      <ul className="marketplace-checks">
        <li>{t('marketplace.bindingRequirement')}</li>
        <li>{t('marketplace.metricsRequirement')}</li>
      </ul>
    </>}
    <div className="marketplace-actions">
      {details && app.status !== 'offline' && <Link className="primary-button" to={INSTALL}>{t('marketplace.install')}</Link>}
      {!details && <Link className="secondary-button" to={DETAILS}>{t('marketplace.details')}</Link>}
    </div>
  </section>
}

export function MarketplacePage() {
  const { t } = useTranslation('platform')
  const { pathname } = useLocation()
  const installing = pathname === INSTALL
  const installed = pathname === INSTALLED
  const details = pathname === DETAILS
  const heading = installing ? 'install' : installed ? 'installed' : details ? 'toa' : 'title'
  return <section className="settings-page marketplace-page">
    {(details || installing) && <Link className="back-link" to={installing ? DETAILS : MARKETPLACE}>
      <ArrowLeft size={14} aria-hidden="true" />{t(installing ? 'marketplace.details' : 'marketplace.title')}
    </Link>}
    <header className="page-heading">
      <div><h1>{t(`marketplace.${heading}`)}</h1><p>{t(`marketplace.intro.${heading}`)}</p></div>
    </header>
    {!details && !installing && <nav className="marketplace-nav" aria-label={t('marketplace.title')}>
      <NavLink end to={MARKETPLACE}>{t('marketplace.catalog')}</NavLink>
      <NavLink to={INSTALLED}>{t('marketplace.installed')}</NavLink>
    </nav>}
    {installing || installed ? <TenantSelection key={heading} installing={installing} /> : <CatalogPage details={details} />}
  </section>
}
