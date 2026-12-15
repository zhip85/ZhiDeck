import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { ConfirmDialog } from '../../components/ConfirmDialog'
import './app-management.css'

type Mount = { app_status: 'unregistered' | 'active' | 'offline'; enabled: boolean; bound: boolean; row_version: number }

export function PlatformAppMountPanel({ app, tenantId, canEnable }: { app: 'toa' | 'devauto'; tenantId: string; canEnable: boolean }) {
  const { t } = useTranslation(['settings', 'common'])
  const [state, setState] = useState<Mount>()
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState(false)
  const [confirmDisable, setConfirmDisable] = useState(false)
  const endpoint = `/api/v1/platform/tenants/${tenantId}/app-management/${app}`

  useEffect(() => {
    const controller = new AbortController()
    apiRequest<Mount>(endpoint, { signal: controller.signal })
      .then(setState)
      .catch((failure: Error) => { if (!controller.signal.aborted) setError(failure.message) })
    return () => controller.abort()
  }, [endpoint, attempt])

  async function save(enabled: boolean) {
    if (!state || busy) return
    setBusy(true)
    setError('')
    try {
      setState(await apiRequest<Mount>(endpoint, {
        method: 'PUT',
        body: JSON.stringify({
          enabled,
          row_version: state.row_version,
          ...(app === 'toa' && { retry_binding: enabled && state.enabled }),
        }),
      }))
      setConfirmDisable(false)
    } catch (failure) {
      if (!enabled) throw failure
      setError(failure instanceof Error ? failure.message : t('common:requestFailed'))
    } finally {
      setBusy(false)
    }
  }

  return <section className="panel toa-panel">
    <h2>{t(`${app}.title`)}</h2>
    {!state && !error && <p role="status">{t(`${app}.loading`)}</p>}
    {error && <div>
      <p className="form-error" role="alert">{error}</p>
      <button type="button" className="secondary-button" onClick={() => {
        setError('')
        setState(undefined)
        setAttempt((value) => value + 1)
      }}>{t(`${app}.reload`)}</button>
    </div>}
    {state?.app_status === 'unregistered' && <p>{t(`${app}.unregistered`)}</p>}
    {state?.app_status === 'offline' && <p>{t(`${app}.offline`)}</p>}
    {state && state.app_status !== 'offline' && <>
      {state.app_status === 'active' && <p role="status">{t(state.enabled ? `${app}.enabled` : `${app}.disabled`)}</p>}
      {app === 'toa' && state.enabled && <p role="status">{t(state.bound ? 'toa.platformBound' : 'toa.platformUnbound')}</p>}
      {app === 'toa' && state.enabled && !state.bound && canEnable &&
        <button type="button" className="primary-button" onClick={() => void save(true)} disabled={busy}>
          {busy ? t(`${app}.saving`) : t('toa.retryBinding')}
        </button>}
      {state.enabled && <button type="button" className="secondary-button" onClick={() => setConfirmDisable(true)} disabled={busy}>
        {t(`${app}.disable`)}
      </button>}
      {!state.enabled && canEnable && <button type="button" className="primary-button" onClick={() => void save(true)} disabled={busy}>
        {busy ? t(`${app}.saving`) : t(`${app}.enable`)}
      </button>}
    </>}
    {confirmDisable && <ConfirmDialog
      title={t(`${app}.disable`)}
      body={t(`${app}.disableConfirm`)}
      confirmLabel={t(`${app}.disable`)}
      danger
      onConfirm={() => save(false)}
      onCancel={() => setConfirmDisable(false)}
    />}
  </section>
}
