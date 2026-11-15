import { useState } from 'react'
import type { FormEvent } from 'react'
import { Hexagon } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { LanguageSwitch } from '../../i18n/LanguageSwitch'

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <main className="login-screen">
      <section className="login-panel">
        <div className="login-language"><LanguageSwitch /></div>
        <Link className="brand login-brand" to="/" aria-label="BeeWork">
          <span className="brand-mark"><Hexagon size={22} strokeWidth={2.2} /><span /></span>
          <span className="brand-word">BeeWork</span>
        </Link>
        {children}
      </section>
    </main>
  )
}

/** “忘记密码”: asks for the address and says the same thing whether or not it belongs to an account. */
export function ForgotPasswordPage() {
  const { t } = useTranslation('auth')
  const location = useLocation()
  const back = new URLSearchParams(location.search).get('portal') ? '/portal/login' : '/'
  const [email, setEmail] = useState('')
  const [sent, setSent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await apiRequest('/api/v1/auth/password/forgot', { method: 'POST', body: JSON.stringify({ email: email.trim() }) })
      setSent(true)
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('reset.failed'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Shell>
      <h1>{t('reset.forgotTitle')}</h1>
      {sent ? (
        <>
          <p className="login-description" role="status">{t('reset.sent')}</p>
          <Link className="portal-link" to={back}>{t('reset.backToLogin')}</Link>
        </>
      ) : (
        <form className="login-form" onSubmit={submit}>
          <p className="login-description">{t('reset.forgotHint')}</p>
          <label htmlFor="forgot-email">{t('reset.email')}</label>
          <input autoComplete="username" id="forgot-email" onChange={(event) => setEmail(event.target.value)} required type="email" value={email} />
          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="primary-button" disabled={busy || !email.trim()} type="submit">{busy ? t('reset.sending') : t('reset.send')}</button>
          <Link className="portal-link" to={back}>{t('reset.backToLogin')}</Link>
        </form>
      )}
    </Shell>
  )
}

/** The page the emailed link opens: choose a new password with the one-time token. */
export function ResetPasswordPage() {
  const { t } = useTranslation('auth')
  const location = useLocation()
  const token = new URLSearchParams(location.search).get('token') ?? ''
  const [password, setPassword] = useState('')
  const [again, setAgain] = useState('')
  const [done, setDone] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const mismatch = again.length > 0 && again !== password

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (mismatch) return
    setBusy(true)
    setError('')
    try {
      await apiRequest('/api/v1/auth/password/reset', { method: 'POST', body: JSON.stringify({ token, new_password: password }) })
      setDone(true)
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('reset.failed'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Shell>
      <h1>{t('reset.resetTitle')}</h1>
      {done ? (
        <>
          <p className="login-description" role="status">{t('reset.done')}</p>
          <Link className="primary-button" to="/">{t('reset.backToLogin')}</Link>
        </>
      ) : !token ? (
        <p className="form-error" role="alert">{t('reset.noToken')}</p>
      ) : (
        <form className="login-form" onSubmit={submit}>
          <p className="login-description">{t('reset.resetHint')}</p>
          <label htmlFor="reset-password">{t('reset.newPassword')}</label>
          <input autoComplete="new-password" id="reset-password" minLength={12} onChange={(event) => setPassword(event.target.value)} required type="password" value={password} />
          <label htmlFor="reset-again">{t('reset.again')}</label>
          <input autoComplete="new-password" id="reset-again" onChange={(event) => setAgain(event.target.value)} required type="password" value={again} />
          {mismatch && <p className="form-error" role="alert">{t('reset.mismatch')}</p>}
          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="primary-button" disabled={busy || mismatch || password.length < 12} type="submit">{busy ? t('reset.saving') : t('reset.save')}</button>
        </form>
      )}
    </Shell>
  )
}
