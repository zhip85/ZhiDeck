import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { apiRequest } from '../../api'
import { ConfirmDialog } from '../../components/ConfirmDialog'
import './app-management.css'

type Mount = { app_status: 'unregistered' | 'active' | 'offline'; enabled: boolean; bound: boolean; row_version: number }
type AppKey = 'toa' | 'devauto'

const APPS: AppKey[] = ['toa', 'devauto']

export function TenantInstalledApps({ tenantId, canEnable }: { tenantId: string; canEnable: boolean }) {
  const { t } = useTranslation(['settings', 'platform', 'common'])
  const [mounts, setMounts] = useState<Partial<Record<AppKey, Mount>>>({})
  const [errors, setErrors] = useState<Partial<Record<AppKey, string | undefined>>>({})
  const [busy, setBusy] = useState<AppKey | undefined>()
  const [confirmDisable, setConfirmDisable] = useState<AppKey | undefined>()
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    for (const app of APPS) {
      apiRequest<Mount>(`/api/v1/platform/tenants/${tenantId}/app-management/${app}`, { signal: controller.signal })
        .then((mount) => {
          if (!controller.signal.aborted) setMounts((prev) => ({ ...prev, [app]: mount }))
        })
        .catch((failure: unknown) => {
          if (!controller.signal.aborted) {
            setErrors((prev) => ({ ...prev, [app]: failure instanceof Error ? failure.message : null }))
          }
        })
    }
    return () => controller.abort()
  }, [tenantId, attempt])

  async function save(app: AppKey, current: Mount, enabled: boolean) {
    if (busy) return
    setBusy(app)
    setErrors((prev) => ({ ...prev, [app]: undefined }))
    try {
      const mount = await apiRequest<Mount>(`/api/v1/platform/tenants/${tenantId}/app-management/${app}`, {
        method: 'PUT',
        body: JSON.stringify({
          enabled,
          row_version: current.row_version,
          ...(app === 'toa' && { retry_binding: enabled && current.enabled }),
        }),
      })
      setMounts((prev) => ({ ...prev, [app]: mount }))
      setConfirmDisable(undefined)
    } catch (failure) {
      setErrors((prev) => ({ ...prev, [app]: failure instanceof Error ? failure.message : t('common:requestFailed') }))
    } finally {
      setBusy(undefined)
    }
  }

  return <section className="panel app-management-panel">
    <h2>{t('platform:marketplace.installed')}</h2>
    <ul className="app-management-list">
      {APPS.map((app) => {
        const mount = mounts[app]
        const error = errors[app]
        return <li key={app} className="app-management-row">
          <h3>{t(`settings:${app}.title`)}</h3>
          {!mount && !error && <p role="status">{t(`settings:${app}.loading`)}</p>}
          {error !== undefined && <div>
            <p className="form-error" role="alert">{error ?? t('common:requestFailed')}</p>
            <button type="button" className="secondary-button" onClick={() => {
              setMounts({})
              setErrors({})
              setAttempt((value) => value + 1)
            }}>
              {t(`settings:${app}.reload`)}
            </button>
          </div>}
          {mount?.app_status === 'unregistered' && <p>{t(`settings:${app}.unregistered`)}</p>}
          {mount?.app_status === 'offline' && <p>{t(`settings:${app}.offline`)}</p>}
          {mount && mount.app_status !== 'offline' && <>
            {mount.app_status === 'active' && <p role="status">{t(`settings:${mount.enabled ? `${app}.enabled` : `${app}.disabled`}`)}</p>}
            {app === 'toa' && mount.enabled && <p role="status">{t(`settings:toa.${mount.bound ? 'platformBound' : 'platformUnbound'}`)}</p>}
            <div className="app-management-entries">
              {app === 'toa' && mount.enabled && !mount.bound && canEnable &&
                <button type="button" className="primary-button" onClick={() => void save(app, mount, true)} disabled={busy === app}>
                  {busy === app ? t('settings:toa.saving') : t('settings:toa.retryBinding')}
                </button>}
              {mount.enabled &&
                <button type="button" className="secondary-button" onClick={() => setConfirmDisable(app)} disabled={busy === app}>
                  {t(`settings:${app}.disable`)}
                </button>}
              {!mount.enabled && mount.app_status === 'active' && canEnable &&
                <button type="button" className="primary-button" onClick={() => void save(app, mount, true)} disabled={busy === app}>
                  {busy === app ? t(`settings:${app}.saving`) : t(`settings:${app}.enable`)}
                </button>}
              {mount.enabled && app === 'toa' && <Link className="text-button" to="/app-management/toa">{t('platform:marketplace.configuration')}</Link>}
              {mount.enabled && app === 'devauto' && <Link className="text-button" to="/portal/devauto">{t('settings:devauto.console')}</Link>}
            </div>
          </>}
        </li>
      })}
    </ul>
    {confirmDisable && mounts[confirmDisable] && <ConfirmDialog
      title={t(`settings:${confirmDisable}.disable`)}
      body={t(`settings:${confirmDisable}.disableConfirm`)}
      confirmLabel={t(`settings:${confirmDisable}.disable`)}
      danger
      onConfirm={() => void save(confirmDisable, mounts[confirmDisable] as Mount, false)}
      onCancel={() => setConfirmDisable(undefined)}
    />}
  </section>
}
