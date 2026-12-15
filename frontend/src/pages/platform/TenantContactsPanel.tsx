import { useTranslation } from 'react-i18next'
import { useCallback, useEffect, useState } from 'react'
import { apiRequest } from '../../api'
type Contact = {
  id: string
  name: string
  email: string
  duty: 'billing' | 'security'
  status: string
  row_version: number
}
export function TenantContactsPanel({ tenantId }: { tenantId: string }) {
  const { t } = useTranslation('platform')
  const [contacts, setContacts] = useState<Contact[]>([])
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [duty, setDuty] = useState<'billing' | 'security'>('billing')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [samePrimary, setSamePrimary] = useState(true)
  const [billingName, setBillingName] = useState('')
  const [billingEmail, setBillingEmail] = useState('')
  const [profileVersion, setProfileVersion] = useState(0)
  const url = `/api/v1/platform/tenants/${tenantId}/contacts`
  const readContacts = useCallback(async () => {
    return Promise.all([
      apiRequest<Contact[]>(url),
      apiRequest<{ row_version: number }>(`/api/v1/platform/tenants/${tenantId}/profile`),
      apiRequest<{ admin_email: string | null; admin_invitation_email: string | null }>(
        `/api/v1/platform/tenants/${tenantId}`,
      ),
    ])
  }, [tenantId, url])
  const adoptContacts = useCallback(([rows, profile, tenant]: Awaited<ReturnType<typeof readContacts>>) => {
    setContacts(rows)
    setProfileVersion(profile.row_version)
    const billing = rows.find((row) => row.duty === 'billing')
    setSamePrimary(!billing || billing.email === (tenant.admin_email ?? tenant.admin_invitation_email))
    setBillingName(billing?.name ?? '')
    setBillingEmail(billing?.email ?? '')
  }, [])
  async function changeContact(row: Contact, action: 'resend' | 'remove') {
    setBusy(true)
    setError('')
    try {
      await apiRequest(`${url}/${row.id}${action === 'resend' ? '/resend' : ''}`, {
        method: action === 'resend' ? 'POST' : 'DELETE',
        body: JSON.stringify({ row_version: row.row_version }),
      })
      adoptContacts(await readContacts())
    } catch (err) {
      setError(err instanceof Error ? err.message : t('tenantCompletion.saveFailed'))
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => {
    let active = true
    readContacts()
      .then((result) => {
        if (active) adoptContacts(result)
      })
      .catch((err: Error) => {
        if (active) setError(err.message)
      })
    return () => {
      active = false
    }
  }, [readContacts, adoptContacts])
  return (
    <section className="panel tenant-form-page">
      <h2>{t('tenantCompletion.billingAndSecurityContacts')}</h2>
      {error && (
        <p className="members-error" role="alert">
          {error}
        </p>
      )}
      <p>{t('tenantCompletion.contactRemovalHint')}</p>
      <form
        onSubmit={async (event) => {
          event.preventDefault()
          setBusy(true)
          setError('')
          try {
            await apiRequest(`/api/v1/platform/tenants/${tenantId}/billing-contact`, {
              method: 'PUT',
              body: JSON.stringify({
                same_primary: samePrimary,
                row_version: profileVersion,
                ...(!samePrimary ? { name: billingName, email: billingEmail } : {}),
              }),
            })
            adoptContacts(await readContacts())
            setName('')
            setEmail('')
          } catch (err) {
            setError(err instanceof Error ? err.message : t('tenantCompletion.saveFailed'))
          } finally {
            setBusy(false)
          }
        }}
      >
        <h3>{t('tenantCompletion.synchronizeTheBillingAdministrator')}</h3>
        <label>
          <input type="checkbox" checked={samePrimary} onChange={(event) => setSamePrimary(event.target.checked)} />
          {t('tenantCompletion.samePersonAsThePrimaryAdministrator')}
        </label>
        {!samePrimary && (
          <>
            <label>
              {t('tenantCompletion.billingName')}
              <input
                required
                maxLength={120}
                value={billingName}
                onChange={(event) => setBillingName(event.target.value)}
              />
            </label>
            <label>
              {t('tenantCompletion.billingEmail')}
              <input
                required
                type="email"
                value={billingEmail}
                onChange={(event) => setBillingEmail(event.target.value)}
              />
            </label>
          </>
        )}
        <button disabled={busy || !profileVersion} type="submit">
          {t('tenantCompletion.saveBillingAdministrator')}
        </button>
      </form>
      <table className="members-table">
        <thead>
          <tr>
            <th>{t('tenantCompletion.name')}</th>
            <th>{t('tenantCompletion.email')}</th>
            <th>{t('tenantCompletion.duty')}</th>
            <th>{t('tenantCompletion.status')}</th>
            <th>{t('tenantCompletion.action')}</th>
          </tr>
        </thead>
        <tbody>
          {contacts.map((row) => (
            <tr key={row.id}>
              <td>{row.name}</td>
              <td>{row.email}</td>
              <td>
                {row.duty === 'billing'
                  ? t('tenantCompletion.billingAdministrator')
                  : t('tenantCompletion.securityAdministrator')}
              </td>
              <td>{t(`tenantUi.contactStatuses.${row.status}`, { defaultValue: '—' })}</td>
              <td>
                {['pending', 'expired'].includes(row.status) && (
                  <button type="button" disabled={busy} onClick={() => void changeContact(row, 'resend')}>
                    {t('tenantCompletion.resendInvitation')}
                  </button>
                )}
                <button type="button" disabled={busy} onClick={() => void changeContact(row, 'remove')}>
                  {t('tenantCompletion.removeContact')}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <form
        onSubmit={async (event) => {
          event.preventDefault()
          setBusy(true)
          setError('')
          try {
            await apiRequest(url, { method: 'POST', body: JSON.stringify({ name, email, duty }) })
            adoptContacts(await readContacts())
            setName('')
            setEmail('')
          } catch (err) {
            setError(err instanceof Error ? err.message : t('tenantCompletion.saveFailed'))
          } finally {
            setBusy(false)
          }
        }}
      >
        <div className="tenant-create-form">
          <label>
            {t('tenantCompletion.name')}
            <input required maxLength={120} value={name} onChange={(event) => setName(event.target.value)} />
          </label>
          <label>
            {t('tenantCompletion.email')}
            <input required type="email" value={email} onChange={(event) => setEmail(event.target.value)} />
          </label>
          <label>
            {t('tenantCompletion.contactDuty')}
            <select value={duty} onChange={(event) => setDuty(event.target.value as typeof duty)}>
              <option value="billing">{t('tenantCompletion.billingAdministrator')}</option>
              <option value="security">{t('tenantCompletion.securityAdministrator')}</option>
            </select>
          </label>
        </div>
        <button className="secondary-button" type="submit" disabled={busy}>
          {t('tenantCompletion.addContact')}
        </button>
      </form>
    </section>
  )
}
