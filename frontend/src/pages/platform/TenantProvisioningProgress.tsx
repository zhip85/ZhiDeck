import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { apiRequest } from '../../api'
import type { PlatformTenant } from '../../types'

export type Provisioning = { id: string; tenant_id: string; status: string; steps: string[]; completed: string[]; failed_step: string | null; error: string | null; can_retry: boolean }

export function TenantProvisioningProgress({ id }: { id: string }) {
  const { t } = useTranslation('platform')
  const [progress, setProgress] = useState<Provisioning | null>(null)
  const [error, setError] = useState('')
  const [retrying, setRetrying] = useState(false)
  const [tenant, setTenant] = useState<PlatformTenant | null>(null)
  useEffect(() => {
    let active = true
    let timer: ReturnType<typeof setTimeout> | undefined
    async function load() {
      try {
        const value = await apiRequest<Provisioning>(`/api/v1/platform/tenant-provisionings/${id}`)
        if (!active) return
        setProgress(value)
        setError('')
        if (value.status !== 'succeeded') timer = setTimeout(load, 2000)
        else {
          const created = await apiRequest<PlatformTenant>(`/api/v1/platform/tenants/${value.tenant_id}`)
          if (active) setTenant(created)
        }
      } catch (requestError) {
        if (!active) return
        setError(requestError instanceof Error ? requestError.message : t('provisioning.loadFailed'))
        timer = setTimeout(load, 5000)
      }
    }
    void load()
    return () => { active = false; if (timer) clearTimeout(timer) }
  }, [id, t])

  async function retry() {
    setRetrying(true)
    try {
      setProgress(await apiRequest<Provisioning>(`/api/v1/platform/tenant-provisionings/${id}/retry`, { method: 'POST' }))
      setError('')
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('provisioning.loadFailed'))
    } finally { setRetrying(false) }
  }

  return <div className="panel tenant-form-page" aria-live="polite">
    <h1>{t(progress?.status === 'succeeded' ? 'provisioning.succeeded' : 'provisioning.title')}</h1>
    <p>{t('provisioning.hint')}</p>
    {progress && <ol>{progress.steps.map((step) => <li key={step}>
      {t(`provisioning.steps.${step}`)} — {t(progress.completed.includes(step) ? 'provisioning.complete' : progress.failed_step === step ? 'provisioning.failed' : 'provisioning.pending')}
    </li>)}</ol>}
    {(error || progress?.error) && <p className="members-error" role="alert">{error || progress?.error}</p>}
    {tenant && <p>{t('tenantCompletion.provisionedSummary', {name: tenant.name, console: `https://${tenant.slug}.beework.ai`, email: tenant.admin_email ?? tenant.admin_invitation_email ?? '—'})}</p>}
    {progress?.can_retry && <button className="secondary-button" disabled={retrying} onClick={() => void retry()} type="button">{t('provisioning.retry')}</button>}
    <Link className="secondary-button" to="/platform/tenants">{t('provisioning.back')}</Link>
    {progress?.status === 'succeeded' && <Link className="secondary-button" to={`/platform/tenants/${progress.tenant_id}`}>{t('tenantCompletion.viewTenantDetails')}</Link>}
  </div>
}
