import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { formatDateTime } from '../../i18n/format'

type Settings = {
  source: 'database' | 'environment'
  transport: 'smtp' | 'console'
  host: string
  port: number
  username: string
  has_password: boolean
  use_tls: boolean
  use_ssl: boolean
  mail_from: string
  updated_at: string | null
  updated_by_name: string | null
}
type Security = 'none' | 'starttls' | 'ssl'
type Form = { transport: 'smtp' | 'console'; host: string; port: string; username: string; password: string; clearPassword: boolean; security: Security; mail_from: string }
type TestResult = { ok: boolean; error: string | null; recipient_masked: string }

const FAILURE_CODES = ['recipient_refused', 'smtp_auth_failed', 'smtp_unreachable', 'invalid_message']
const DEFAULT_PORT: Record<Security, string> = { none: '25', starttls: '587', ssl: '465' }

function toForm(settings: Settings): Form {
  return {
    transport: settings.transport, host: settings.host, port: String(settings.port), username: settings.username, password: '', clearPassword: false,
    security: settings.use_ssl ? 'ssl' : settings.use_tls ? 'starttls' : 'none', mail_from: settings.mail_from,
  }
}

function toBody(form: Form) {
  return {
    transport: form.transport, host: form.host.trim(), port: Number(form.port) || 0, username: form.username.trim(),
    password: form.password ? form.password : null, clear_password: form.clearPassword,
    use_tls: form.security === 'starttls', use_ssl: form.security === 'ssl', mail_from: form.mail_from.trim(),
  }
}

/** The platform's outbound mail server: see what is in force, change it, and send a test mail before relying on it. */
export function MailSettingsPanel() {
  const { t } = useTranslation('platform')
  const [settings, setSettings] = useState<Settings | null>(null)
  const [form, setForm] = useState<Form | null>(null)
  const [testTo, setTestTo] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [saving, setSaving] = useState(false)
  const [testing, setTesting] = useState(false)
  const [result, setResult] = useState<TestResult | null>(null)

  const load = useCallback(async () => {
    try {
      const loaded = await apiRequest<Settings>('/api/v1/platform/mail/settings')
      setSettings(loaded)
      setForm(toForm(loaded))
      setError('')
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('mailPage.settings.loadFailed'))
    }
  }, [t])

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial load
    void load()
  }, [load])

  if (!form || !settings) return <section className="mail-settings"><p>{error || t('mailPage.loading')}</p></section>

  const update = (patch: Partial<Form>) => { setForm({ ...form, ...patch }); setNotice(''); setResult(null) }
  const smtp = form.transport === 'smtp'
  const dirty = JSON.stringify(form) !== JSON.stringify(toForm(settings))

  async function save() {
    if (!form) return
    setSaving(true)
    setError('')
    setNotice('')
    try {
      const saved = await apiRequest<Settings>('/api/v1/platform/mail/settings', { method: 'PUT', body: JSON.stringify(toBody(form)) })
      setSettings(saved)
      setForm(toForm(saved))
      setNotice(t('mailPage.settings.saved'))
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('mailPage.settings.saveFailed'))
    } finally {
      setSaving(false)
    }
  }

  async function sendTest() {
    if (!form) return
    setTesting(true)
    setError('')
    setResult(null)
    try {
      const body = { to: testTo.trim() || null, settings: dirty ? toBody(form) : null }
      setResult(await apiRequest<TestResult>('/api/v1/platform/mail/test', { method: 'POST', body: JSON.stringify(body) }))
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('mailPage.settings.testFailed'))
    } finally {
      setTesting(false)
    }
  }

  return (
    <section className="mail-settings" aria-label={t('mailPage.settings.title')}>
      <h2>{t('mailPage.settings.title')}</h2>
      <p className={`mail-source${settings.source === 'database' ? ' saved' : ''}`}>
        {settings.source === 'database'
          ? t('mailPage.settings.sourceDatabase', { who: settings.updated_by_name ?? '—', when: settings.updated_at ? formatDateTime(settings.updated_at) : '—' })
          : t('mailPage.settings.sourceEnvironment')}
      </p>
      {settings.transport === 'console' && <p className="form-error" role="status">{t('mailPage.settings.consoleWarning')}</p>}
      <div className="mail-settings-grid">
        <label>{t('mailPage.settings.transport')}
          <select value={form.transport} onChange={(event) => update({ transport: event.target.value as Form['transport'] })}>
            <option value="smtp">{t('mailPage.settings.transports.smtp')}</option>
            <option value="console">{t('mailPage.settings.transports.console')}</option>
          </select>
        </label>
        <label>{t('mailPage.settings.from')}
          <input maxLength={320} onChange={(event) => update({ mail_from: event.target.value })} placeholder="BeeWork <no-reply@example.com>" value={form.mail_from} />
        </label>
        {smtp && <>
          <label>{t('mailPage.settings.host')}
            <input maxLength={255} onChange={(event) => update({ host: event.target.value })} placeholder="smtp.example.com" value={form.host} />
          </label>
          <label>{t('mailPage.settings.security')}
            <select value={form.security} onChange={(event) => {
              const security = event.target.value as Security
              update({ security, port: form.port === DEFAULT_PORT[form.security] ? DEFAULT_PORT[security] : form.port })
            }}>
              <option value="starttls">{t('mailPage.settings.securities.starttls')}</option>
              <option value="ssl">{t('mailPage.settings.securities.ssl')}</option>
              <option value="none">{t('mailPage.settings.securities.none')}</option>
            </select>
          </label>
          <label>{t('mailPage.settings.port')}
            <input inputMode="numeric" onChange={(event) => update({ port: event.target.value.replace(/\D/g, '') })} value={form.port} />
          </label>
          <label>{t('mailPage.settings.username')}
            <input autoComplete="off" maxLength={255} onChange={(event) => update({ username: event.target.value })} placeholder={t('mailPage.settings.usernameHint')} value={form.username} />
          </label>
          <label>{t('mailPage.settings.password')}
            <input
              autoComplete="new-password"
              disabled={form.clearPassword}
              onChange={(event) => update({ password: event.target.value })}
              placeholder={settings.has_password ? t('mailPage.settings.passwordKept') : ''}
              type="password"
              value={form.password}
            />
          </label>
          {settings.has_password && (
            <label className="mail-clear"><input checked={form.clearPassword} onChange={(event) => update({ clearPassword: event.target.checked, password: '' })} type="checkbox" />{t('mailPage.settings.clearPassword')}</label>
          )}
        </>}
      </div>
      {smtp && form.username && form.security === 'none' && <p className="form-error" role="alert">{t('mailPage.settings.plainWarning')}</p>}
      {error && <p className="form-error" role="alert">{error}</p>}
      {notice && <p className="assistants-notice" role="status">{notice}</p>}
      <div className="mail-actions">
        <button className="primary-button" disabled={saving || !dirty} onClick={() => void save()} type="button">{saving ? t('mailPage.settings.saving') : t('mailPage.settings.save')}</button>
        <input aria-label={t('mailPage.settings.testTo')} onChange={(event) => setTestTo(event.target.value)} placeholder={t('mailPage.settings.testToPlaceholder')} type="email" value={testTo} />
        <button className="secondary-button" disabled={testing} onClick={() => void sendTest()} type="button">{testing ? t('mailPage.settings.testing') : t('mailPage.settings.test')}</button>
      </div>
      {dirty && <p className="wizard-muted">{t('mailPage.settings.testDraftHint')}</p>}
      {result && (
        <p className={result.ok ? 'assistants-notice' : 'form-error'} role="status">
          {result.ok
            ? t('mailPage.settings.testOk', { to: result.recipient_masked })
            : t('mailPage.settings.testError', { reason: result.error && FAILURE_CODES.includes(result.error) ? t(`mailPage.failures.${result.error}`) : result.error ?? '' })}
        </p>
      )}
    </section>
  )
}
