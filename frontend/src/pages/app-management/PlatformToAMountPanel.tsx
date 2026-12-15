import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { ConfirmDialog } from '../../components/ConfirmDialog'
import './app-management.css'

type Mount = { app_status: 'unregistered' | 'active' | 'offline'; enabled: boolean; bound: boolean; row_version: number }

export function PlatformToAMountPanel({ tenantId, canEnable }: { tenantId: string; canEnable: boolean }) {
  const { t } = useTranslation(['settings', 'common'])
  const [state, setState] = useState<Mount>()
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState(false)
  const [confirmDisable, setConfirmDisable] = useState(false)
  const endpoint = `/api/v1/platform/tenants/${tenantId}/app-management/toa`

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
        method: 'PUT', body: JSON.stringify({ enabled, row_version: state.row_version, retry_binding: enabled && state.enabled }),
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
    <h2>{t('toa.title')}</h2>
    {!state && !error && <p role="status">{t('toa.loading')}</p>}
    {error && <div>
      <p className="form-error" role="alert">{error}</p>
      <button type="button" className="secondary-button" onClick={() => {
        setError('')
        setState(undefined)
        setAttempt((value) => value + 1)
      }}>{t('toa.reload')}</button>
    </div>}
    {state?.app_status === 'unregistered' && <p>{t('toa.unregistered')}</p>}
    {state?.app_status === 'offline' && <p>{t('toa.offline')}</p>}
    {state && state.app_status !== 'offline' && <>
      {state.app_status === 'active' && <p role="status">{t(state.enabled ? 'toa.enabled' : 'toa.disabled')}</p>}
      {state.enabled && <p role="status">{t(state.bound ? 'toa.platformBound' : 'toa.platformUnbound')}</p>}
      {state.enabled && !state.bound && canEnable &&
        <button type="button" className="primary-button" onClick={() => void save(true)} disabled={busy}>
          {busy ? t('toa.saving') : t('toa.retryBinding')}
        </button>}
      {state.enabled && <button type="button" className="secondary-button" onClick={() => setConfirmDisable(true)} disabled={busy}>
        {t('toa.disable')}
      </button>}
      {!state.enabled && canEnable && <button type="button" className="primary-button" onClick={() => void save(true)} disabled={busy}>
        {busy ? t('toa.saving') : t('toa.enable')}
      </button>}
    </>}
    {confirmDisable && <ConfirmDialog
      title={t('toa.disable')}
      body={t('toa.disableConfirm')}
      confirmLabel={t('toa.disable')}
      danger
      onConfirm={() => save(false)}
      onCancel={() => setConfirmDisable(false)}
    />}
  </section>
}
