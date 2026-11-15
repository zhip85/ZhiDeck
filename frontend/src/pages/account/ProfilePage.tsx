import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Copy, ShieldCheck } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { LanguageSwitch } from '../../i18n/LanguageSwitch'
import { formatRelativeTime } from '../../i18n/format'
import type { CurrentUser } from '../../types'
import { QrCode } from '../channels/QrCode'

type Security = {
  mfa_enabled: boolean
  mfa_pending_setup: boolean
  mfa_required: boolean
  recovery_codes_left: number
  password_changed_at: string | null
  password_expires_at: string | null
  password_rules: { min_length: number; complexity: boolean; max_age_days: number | null }
  restriction: 'mfa_enroll' | 'password_expired' | null
}

/** The signed-in person's own account (GLB-009, SET-032): name, language, password and two-step sign-in. `onChanged` refreshes the current user. */
export function ProfilePage({ user, onChanged }: { user: CurrentUser; onChanged: () => Promise<void> }) {
  const { t } = useTranslation('account')
  const [security, setSecurity] = useState<Security | null>(null)
  const [name, setName] = useState(user.display_name)
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [setup, setSetup] = useState<{ secret: string; uri: string } | null>(null)
  const [code, setCode] = useState('')
  const [codes, setCodes] = useState<string[] | null>(null)
  const [disableForm, setDisableForm] = useState<'disable' | 'renew' | null>(null)
  const [password, setPassword] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(() => {
    apiRequest<Security>('/api/v1/auth/me/security').then(setSecurity).catch((failure: Error) => setError(failure.message))
  }, [])
  useEffect(load, [load])

  const run = async (action: () => Promise<void>) => {
    setError('')
    try { await action() } catch (failure) { setError(failure instanceof Error ? failure.message : t('failed')) }
  }
  const done = async (message: string) => { setNotice(message); load(); await onChanged() }

  const saveName = (event: FormEvent) => { event.preventDefault(); void run(async () => { await apiRequest('/api/v1/auth/me/profile', { method: 'PATCH', body: JSON.stringify({ display_name: name }) }); await done(t('profile.saved')) }) }
  const changePassword = (event: FormEvent) => {
    event.preventDefault()
    void run(async () => {
      await apiRequest('/api/v1/auth/me/password', { method: 'POST', body: JSON.stringify({ current_password: current, new_password: next }) })
      setCurrent(''); setNext('')
      await done(t('password.changed'))
    })
  }
  const startSetup = () => void run(async () => { setCodes(null); setSetup(await apiRequest<{ secret: string; uri: string }>('/api/v1/auth/me/mfa/setup', { method: 'POST' })); load() })
  const confirm = (event: FormEvent) => {
    event.preventDefault()
    void run(async () => {
      const result = await apiRequest<{ recovery_codes: string[] }>('/api/v1/auth/me/mfa/confirm', { method: 'POST', body: JSON.stringify({ code }) })
      setSetup(null); setCode(''); setCodes(result.recovery_codes)
      await done(t('mfa.enabled'))
    })
  }
  const submitSecondary = (event: FormEvent) => {
    event.preventDefault()
    void run(async () => {
      if (disableForm === 'disable') {
        await apiRequest('/api/v1/auth/me/mfa/disable', { method: 'POST', body: JSON.stringify({ password, code }) })
        await done(t('mfa.disabled'))
      } else {
        const result = await apiRequest<{ recovery_codes: string[] }>('/api/v1/auth/me/mfa/recovery-codes', { method: 'POST', body: JSON.stringify({ code }) })
        setCodes(result.recovery_codes)
        await done(t('mfa.renewed'))
      }
      setDisableForm(null); setPassword(''); setCode('')
    })
  }
  const copyCodes = async () => { try { await navigator.clipboard?.writeText((codes ?? []).join('\n')) } catch { /* clipboard unavailable */ } setNotice(t('mfa.copied')) }

  const restriction = security?.restriction ?? user.restriction ?? null
  return (
    <section className="settings-page profile-page">
      <div className="page-heading"><div><h1>{t('title')}</h1><p>{user.email}</p></div></div>
      {restriction && <p className="form-error" role="alert">{t(`restriction.${restriction}`)}</p>}
      {notice && <p className="assistants-notice" role="status">{notice}</p>}
      {error && <p className="form-error" role="alert">{error}</p>}

      <form className="detail-card" onSubmit={saveName}>
        <h2>{t('profile.title')}</h2>
        <label>{t('profile.name')}<input maxLength={120} onChange={(event) => setName(event.target.value)} required value={name} /></label>
        <div className="profile-language"><span>{t('profile.language')}</span><LanguageSwitch /></div>
        <button className="primary-button" disabled={!name.trim() || name.trim() === user.display_name} type="submit">{t('save')}</button>
      </form>

      <form className="detail-card" onSubmit={changePassword}>
        <h2>{t('password.title')}</h2>
        {security && (
          <p className="wizard-muted">
            {t('password.rules', { length: security.password_rules.min_length })}{security.password_rules.complexity ? t('password.complexity') : ''}
            {security.password_expires_at ? ` ${t('password.expires', { when: formatRelativeTime(security.password_expires_at) })}` : ''}
          </p>
        )}
        <label>{t('password.current')}<input autoComplete="current-password" onChange={(event) => setCurrent(event.target.value)} required type="password" value={current} /></label>
        <label>{t('password.new')}<input autoComplete="new-password" onChange={(event) => setNext(event.target.value)} required type="password" value={next} /></label>
        <small className="wizard-muted">{t('password.hint')}</small>
        <button className="primary-button" disabled={!current || !next} type="submit">{t('password.change')}</button>
      </form>

      <section className="detail-card">
        <h2><ShieldCheck size={16} /> {t('mfa.title')}</h2>
        <p className="wizard-muted">{t('mfa.intro')}{security?.mfa_required && ` ${t('mfa.required')}`}</p>
        {security && !security.mfa_enabled && !setup && <button className="primary-button" onClick={startSetup} type="button">{t('mfa.enable')}</button>}
        {setup && (
          <form className="mfa-setup" onSubmit={confirm}>
            <p>{t('mfa.scan')}</p>
            <QrCode label={t('mfa.qr')} text={setup.uri} />
            <p className="wizard-muted">{t('mfa.manual')} <code>{setup.secret}</code></p>
            <label>{t('mfa.code')}<input autoComplete="one-time-code" inputMode="numeric" maxLength={8} onChange={(event) => setCode(event.target.value)} required value={code} /></label>
            <button className="primary-button" disabled={!code.trim()} type="submit">{t('mfa.confirm')}</button>
          </form>
        )}
        {security?.mfa_enabled && (
          <>
            <p>{t('mfa.on', { left: security.recovery_codes_left })}</p>
            <div className="row-actions">
              <button className="secondary-button" onClick={() => setDisableForm(disableForm === 'renew' ? null : 'renew')} type="button">{t('mfa.renew')}</button>
              {!security.mfa_required && <button className="secondary-button" onClick={() => setDisableForm(disableForm === 'disable' ? null : 'disable')} type="button">{t('mfa.disable')}</button>}
            </div>
            {disableForm && (
              <form className="mfa-setup" onSubmit={submitSecondary}>
                {disableForm === 'disable' && <label>{t('password.current')}<input autoComplete="current-password" onChange={(event) => setPassword(event.target.value)} required type="password" value={password} /></label>}
                <label>{t('mfa.code')}<input autoComplete="one-time-code" inputMode="numeric" maxLength={8} onChange={(event) => setCode(event.target.value)} required value={code} /></label>
                <button className="primary-button" disabled={!code.trim()} type="submit">{disableForm === 'disable' ? t('mfa.disable') : t('mfa.renew')}</button>
              </form>
            )}
          </>
        )}
        {codes && (
          <div className="key-reveal" role="alert">
            <strong>{t('mfa.codesTitle')}</strong>
            <code className="recovery-codes">{codes.join('  ')}</code>
            <button className="primary-button" onClick={() => void copyCodes()} type="button"><Copy size={14} /> {t('mfa.copy')}</button>
            <button className="secondary-button" onClick={() => setCodes(null)} type="button">{t('mfa.saved')}</button>
          </div>
        )}
      </section>
    </section>
  )
}
