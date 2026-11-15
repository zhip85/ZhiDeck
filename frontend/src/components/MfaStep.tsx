import { useState } from 'react'
import type { FormEvent } from 'react'
import { useTranslation } from 'react-i18next'

/** The second step of signing in (T-093): the code of the authenticator app, or a recovery code when the phone is gone. */
export function MfaStep({ onSubmit, onCancel, className = '' }: { onSubmit: (code: string, recoveryCode: string) => Promise<void>; onCancel: () => void; className?: string }) {
  const { t } = useTranslation('auth')
  const [recovery, setRecovery] = useState(false)
  const [value, setValue] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await onSubmit(recovery ? '' : value.trim(), recovery ? value.trim() : '')
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : t('mfa.failed'))
      setBusy(false)
    }
  }

  return (
    <form className={`login-form ${className}`} onSubmit={(event) => void submit(event)}>
      <h2>{t('mfa.title')}</h2>
      <p className="wizard-muted">{recovery ? t('mfa.recoveryHint') : t('mfa.hint')}</p>
      <label htmlFor="mfa-code">{recovery ? t('mfa.recoveryLabel') : t('mfa.codeLabel')}</label>
      <input
        autoComplete="one-time-code"
        autoFocus
        id="mfa-code"
        inputMode={recovery ? 'text' : 'numeric'}
        maxLength={recovery ? 20 : 8}
        onChange={(event) => setValue(event.target.value)}
        required
        value={value}
      />
      {error && <p className="login-error" role="alert">{error}</p>}
      <button className="primary-button login-submit" disabled={busy || !value.trim()} type="submit">{busy ? t('mfa.verifying') : t('mfa.verify')}</button>
      <button className="text-button" onClick={() => { setRecovery(!recovery); setValue(''); setError('') }} type="button">{recovery ? t('mfa.useCode') : t('mfa.useRecovery')}</button>
      <button className="text-button" onClick={onCancel} type="button">{t('mfa.back')}</button>
    </form>
  )
}
