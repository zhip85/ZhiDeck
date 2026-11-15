import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { ShieldCheck } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { SettingsTabs } from './SettingsTabs'

type Policy = {
  enforce_sso: boolean
  mfa_mode: 'off' | 'admins' | 'all'
  password_min_length: number
  password_complexity: boolean
  password_max_age_days: number | null
  session_idle_minutes: number | null
  ip_allowlist: string[]
  row_version: number
  your_ip: string | null
  lockout_max_failures: number
  lockout_minutes: number
  sso_available: boolean
}

/** Sign-in security of the tenant (SET-032): two-step sign-in, password rules, session timeout, IP allow-list. A change applies from each person's next sign-in. */
export function LoginSecurityPage({ tenantId, canEdit }: { tenantId: string; canEdit: boolean }) {
  const { t } = useTranslation('settings')
  const [policy, setPolicy] = useState<Policy | null>(null)
  const [ips, setIps] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  const load = useCallback(() => {
    apiRequest<Policy>('/api/v1/tenant/login-policy', {}, tenantId)
      .then((value) => { setPolicy(value); setIps(value.ip_allowlist.join('\n')); setError('') })
      .catch((failure: Error) => setError(failure.message))
  }, [tenantId])
  useEffect(load, [load])

  const set = (next: Partial<Policy>) => setPolicy((current) => (current ? { ...current, ...next } : current))

  async function save(event: FormEvent) {
    event.preventDefault()
    if (!policy) return
    setSaving(true)
    setError('')
    try {
      const saved = await apiRequest<Policy>('/api/v1/tenant/login-policy', {
        method: 'PUT',
        body: JSON.stringify({ ...policy, ip_allowlist: ips.split(/[\n,;，；\s]+/).map((item) => item.trim()).filter(Boolean) }),
      }, tenantId)
      setPolicy(saved)
      setIps(saved.ip_allowlist.join('\n'))
      setNotice(t('security.saved'))
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : t('security.failed'))
    } finally {
      setSaving(false)
    }
  }

  const number = (value: string): number | null => (value.trim() === '' ? null : Number(value))
  return (
    <section className="settings-page">
      <SettingsTabs />
      <div className="page-heading"><div><h1><ShieldCheck size={20} /> {t('security.title')}</h1><p>{t('security.subtitle')}</p></div></div>
      {notice && <p className="assistants-notice" role="status">{notice}</p>}
      {error && <p className="form-error" role="alert">{error}</p>}
      {policy && (
        <form className="detail-card security-form" onSubmit={(event) => void save(event)}>
          <fieldset disabled={!canEdit}>
            <legend>{t('security.sso')}</legend>
            <label className="governance-inherit"><input checked={policy.enforce_sso} disabled onChange={(event) => set({ enforce_sso: event.target.checked })} type="checkbox" /><span><strong>{t('security.ssoOn')}</strong><small>{policy.sso_available ? t('security.ssoHint') : t('security.ssoMissing')}</small></span></label>
          </fieldset>
          <fieldset disabled={!canEdit}>
            <legend>{t('security.mfa')}</legend>
            {(['off', 'admins', 'all'] as const).map((mode) => (
              <label className="wizard-radio" key={mode}><input checked={policy.mfa_mode === mode} onChange={() => set({ mfa_mode: mode })} type="radio" name="mfa" /> {t(`security.mfaModes.${mode}`)}</label>
            ))}
            <small className="wizard-muted">{t('security.mfaHint')}</small>
          </fieldset>
          <fieldset disabled={!canEdit}>
            <legend>{t('security.password')}</legend>
            <label>{t('security.minLength')}<input max={64} min={8} onChange={(event) => set({ password_min_length: Number(event.target.value) })} type="number" value={policy.password_min_length} /></label>
            <label className="governance-inherit"><input checked={policy.password_complexity} onChange={(event) => set({ password_complexity: event.target.checked })} type="checkbox" /><span><strong>{t('security.complexity')}</strong></span></label>
            <label>{t('security.maxAge')}<input max={365} min={30} onChange={(event) => set({ password_max_age_days: number(event.target.value) })} placeholder={t('security.never')} type="number" value={policy.password_max_age_days ?? ''} /></label>
          </fieldset>
          <fieldset disabled={!canEdit}>
            <legend>{t('security.session')}</legend>
            <label>{t('security.idle')}<input max={10080} min={15} onChange={(event) => set({ session_idle_minutes: number(event.target.value) })} placeholder={t('security.platformDefault')} type="number" value={policy.session_idle_minutes ?? ''} /><small className="wizard-muted">{t('security.idleHint')}</small></label>
          </fieldset>
          <fieldset disabled={!canEdit}>
            <legend>{t('security.ip')}</legend>
            <textarea aria-label={t('security.ip')} onChange={(event) => setIps(event.target.value)} placeholder="203.0.113.0/24" rows={3} value={ips} />
            <small className="wizard-muted">{t('security.ipHint', { ip: policy.your_ip ?? '—' })}</small>
          </fieldset>
          <p className="wizard-muted">{t('security.lockout', { count: policy.lockout_max_failures, minutes: policy.lockout_minutes })}</p>
          <p className="wizard-muted">{t('security.applies')}</p>
          {canEdit && <button className="primary-button" disabled={saving} type="submit">{saving ? t('security.saving') : t('security.save')}</button>}
        </form>
      )}
    </section>
  )
}
