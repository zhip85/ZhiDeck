import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import './workbench.css'
import { apiRequest } from '../../api'

type DeviceLicense = {
  device_limit: number
  active: number
  remaining: number
  row_version: number
}

export function DeviceLicensePanel({ tenantId, platform = false, editable = false }: {
  tenantId: string
  platform?: boolean
  editable?: boolean
}) {
  const { t } = useTranslation('platform')
  const endpoint = platform ? `/api/v1/platform/tenants/${tenantId}/device-license` : '/api/v1/devices/license'
  const requestTenant = platform ? undefined : tenantId
  const [license, setLicense] = useState<DeviceLicense>()
  const [limit, setLimit] = useState('')
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)
  const [saving, setSaving] = useState(false)
  const [revision, setRevision] = useState(0)
  const dirty = license !== undefined && limit !== String(license.device_limit)

  useEffect(() => {
    const controller = new AbortController()
    apiRequest<DeviceLicense>(endpoint, { signal: controller.signal }, requestTenant).then((value) => {
      if (controller.signal.aborted) return
      setLicense(value)
      setLimit(String(value.device_limit))
    }).catch((reason: Error) => {
      if (!controller.signal.aborted) setError(reason.message)
    })
    return () => controller.abort()
  }, [endpoint, requestTenant, revision])

  useEffect(() => {
    if (!dirty) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  async function save() {
    if (!license || saving) return
    setError('')
    setSaved(false)
    setSaving(true)
    try {
      const value = await apiRequest<DeviceLicense>(endpoint, {
        method: 'PUT',
        body: JSON.stringify({ device_limit: Number(limit), row_version: license.row_version }),
      })
      setLicense(value)
      setLimit(String(value.device_limit))
      setSaved(true)
    } catch (reason) {
      setError((reason as Error).message)
    } finally {
      setSaving(false)
    }
  }

  return <section className="panel workbench-panel">
    <h2>{t('workbench.license')}</h2>
    {license && <>
      <p>{t('workbench.licenseSummary', { limit: license.device_limit, active: license.active, remaining: license.remaining })}</p>
      {editable && <form className="workbench-form" onSubmit={(event) => { event.preventDefault(); void save() }}>
        <label>{t('workbench.limit')}
          <input type="number" aria-describedby="device-license-limit-hint" required min={0} max={1000000} step={1} value={limit} disabled={saving}
            onChange={(event) => { setLimit(event.target.value); setSaved(false) }} />
        </label>
        <p id="device-license-limit-hint" className="wizard-muted">{t('workbench.limitHint')}</p>
        <div className="workbench-form-actions">
          <button type="submit" className="primary-button" disabled={!dirty || saving}>{t(saving ? 'workbench.saving' : 'workbench.save')}</button>
          <button type="button" className="secondary-button" disabled={saving} onClick={() => { setError(''); setRevision((value) => value + 1) }}>{t('workbench.reload')}</button>
          <span role="status">{dirty ? t('workbench.unsaved') : saved ? t('workbench.saved') : ''}</span>
        </div>
      </form>}
    </>}
    {!license && !error && <p role="status">{t('workbench.loading')}</p>}
    {error && <p role="alert" className="form-error">{error}</p>}
    {!license && error && <button type="button" className="secondary-button" onClick={() => { setError(''); setRevision((value) => value + 1) }}>{t('workbench.retry')}</button>}
  </section>
}
