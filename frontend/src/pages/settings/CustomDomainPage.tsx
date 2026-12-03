import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { ConfirmDialog } from '../../components/ConfirmDialog'
import { SettingsTabs } from './SettingsTabs'

type CustomDomain = {
  domain: string
  status: 'pending' | 'active'
  verification_token: string
  dns_record_name: string
  dns_target: string
  verified_at: string | null
  certificate_expires_at: string | null
  row_version: number
}

export function CustomDomainPage({ tenantId, canEdit }: { tenantId: string; canEdit: boolean }) {
  const { t } = useTranslation('settings')
  const [binding, setBinding] = useState<CustomDomain | null>(null)
  const [domain, setDomain] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function load() {
    setLoading(true)
    setError('')
    try {
      const result = await apiRequest<CustomDomain | null>('/api/v1/tenant/custom-domain', {}, tenantId)
      setBinding(result)
      setDomain(result?.domain ?? '')
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('domain.loadFailed'))
    } finally {
      setLoading(false)
    }
  }

  // eslint-disable-next-line react-hooks/exhaustive-deps, react-hooks/set-state-in-effect -- initial load when the tenant changes
  useEffect(() => { void load() }, [tenantId])

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await action()
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('domain.actionFailed'))
    } finally {
      setBusy(false)
    }
  }

  const dirty = domain.trim() !== (binding?.domain ?? '')

  const save = () => void run(async () => {
    const saved = await apiRequest<CustomDomain>('/api/v1/tenant/custom-domain', {
      method: 'PUT',
      body: JSON.stringify({ domain: domain.trim(), row_version: binding?.row_version ?? null }),
    }, tenantId)
    setBinding(saved)
    setDomain(saved.domain)
    setNotice(t('domain.saved'))
  })

  const verify = () => void run(async () => {
    const checked = await apiRequest<CustomDomain>('/api/v1/tenant/custom-domain/verify', { method: 'POST' }, tenantId)
    setBinding(checked)
    setNotice(t('domain.verified'))
  })

  const remove = () => {
    setConfirming(false)
    void run(async () => {
      await apiRequest('/api/v1/tenant/custom-domain', { method: 'DELETE' }, tenantId)
      setBinding(null)
      setDomain('')
      setNotice(t('domain.removed'))
    })
  }

  return (
    <section className="settings-page privacy-page">
      <div className="page-heading">
        <div>
          <p className="section-kicker">{t('domain.title')}</p>
          <h1>{t('domain.title')}</h1>
          <p>{t('domain.subtitle')}</p>
        </div>
      </div>
      <SettingsTabs />
      {loading && <p>{t('domain.loading')}</p>}
      {error && (
        <div className="form-error" role="alert">
          <p>{error}</p>
          <button className="text-button" onClick={() => void load()} type="button">{t('domain.retry')}</button>
        </div>
      )}
      {notice && <p className="assistants-notice" role="status">{notice}</p>}
      {!loading && (
        <div className="privacy-form">
          <label>
            <span>{t('domain.domain')}</span>
            <input
              disabled={!canEdit || busy}
              onChange={(event) => setDomain(event.target.value)}
              placeholder="ai.example.com"
              value={domain}
            />
            <small>{t('domain.domainHint')}</small>
          </label>
          {binding && (
            <>
              <div className="privacy-row">
                <span>{t('domain.status')}</span>
                <strong>{t(`domain.status_${binding.status}`)}</strong>
              </div>
              <div className="privacy-row">
                <span>{t('domain.dnsTarget')}</span>
                <strong><code>{binding.dns_target || t('domain.notConfigured')}</code></strong>
              </div>
              <div className="privacy-row">
                <span>{t('domain.txtName')}</span>
                <strong><code>{binding.dns_record_name}</code></strong>
              </div>
              <div className="privacy-row">
                <span>{t('domain.token')}</span>
                <strong><code>{binding.verification_token}</code></strong>
              </div>
              {binding.verified_at && (
                <div className="privacy-row">
                  <span>{t('domain.verifiedAt')}</span>
                  <strong>{new Date(binding.verified_at).toLocaleString()}</strong>
                </div>
              )}
            </>
          )}
          <p className="wizard-muted">{t('domain.dnsHelp', { target: binding?.dns_target || '…', name: binding?.dns_record_name || '…' })}</p>
          {canEdit ? (
            <div className="kb-form-actions">
              {binding && (
                <button className="secondary-button" disabled={busy} onClick={verify} type="button">{t('domain.verify')}</button>
              )}
              {binding && (
                <button className="secondary-button" disabled={busy} onClick={() => setConfirming(true)} type="button">{t('domain.remove')}</button>
              )}
              <button className="primary-button" disabled={busy || !domain.trim() || !dirty} onClick={save} type="button">
                {busy ? t('domain.saving') : t('domain.save')}
              </button>
            </div>
          ) : (
            <p className="wizard-muted">{t('domain.locked')}</p>
          )}
        </div>
      )}
      {confirming && (
        <ConfirmDialog
          body={t('domain.removeBody')}
          danger
          onCancel={() => setConfirming(false)}
          onConfirm={remove}
          title={t('domain.remove')}
        />
      )}
    </section>
  )
}
