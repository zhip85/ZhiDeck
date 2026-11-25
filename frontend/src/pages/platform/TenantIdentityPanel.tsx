import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { TenantContactsPanel } from './TenantContactsPanel'

type Identity = {
  code: string; opening: string; isolation: string; row_version: number
  company_size: string; country: string; contract_start: string | null; contract_end: string | null
  primary_user_id: string | null; primary_invitation_id: string | null
  customer_success_id: string | null
}
type Candidate = { id: string; name: string; email: string }

export function TenantIdentityPanel({ tenantId }: { tenantId: string }) {
  const { t } = useTranslation('platform')
  const [identity, setIdentity] = useState<Identity | null>(null)
  const [candidates, setCandidates] = useState<Candidate[]>([])
  const [owners, setOwners] = useState<Candidate[]>([])
  const [ownerId, setOwnerId] = useState('')
  const [country, setCountry] = useState('')
  const [size, setSize] = useState('')
  const [target, setTarget] = useState('')
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [migrationRequested, setMigrationRequested] = useState(false)
  useEffect(() => {
    let active = true
    async function loadCandidates(path = `/api/v1/platform/tenants/${tenantId}/primary-admin/candidates`) {
      const rows: Candidate[] = []
      let total = 1
      while (active && rows.length < total) {
        const page = await apiRequest<{ items: Candidate[]; total: number }>(`${path}?limit=100&offset=${rows.length}`)
        rows.push(...page.items)
        total = page.total
        if (page.items.length === 0) break
      }
      return rows
    }
    Promise.all([
      apiRequest<Identity>(`/api/v1/platform/tenants/${tenantId}/profile`),
      loadCandidates(),
      apiRequest<{ requested: boolean }>(`/api/v1/platform/tenants/${tenantId}/migration-request`),
      loadCandidates('/api/v1/platform/customer-success-candidates'),
    ]).then(([profile, admins, migration, ownerCandidates]) => {
      if (!active) return
      setIdentity(profile); setCountry(profile.country); setSize(profile.company_size); setCandidates(admins); setMigrationRequested(migration.requested)
      setOwners(ownerCandidates); setOwnerId(profile.customer_success_id ?? '')
    }).catch((err: Error) => { if (active) setError(err.message) })
    return () => { active = false }
  }, [tenantId])

  async function save(path: string, body: object, method = 'POST') {
    if (!identity) return
    setBusy(true); setError(''); setNotice('')
    try {
      const profile = await apiRequest<Identity>(`/api/v1/platform/tenants/${tenantId}/${path}`, {
        method, body: JSON.stringify({ ...body, row_version: identity.row_version }),
      })
      setIdentity(profile)
      if (path === 'primary-admin/transfer') setTarget('')
      setNotice(t('tenantIdentity.saved'))
    } catch (err) { setError(err instanceof Error ? err.message : t('tenantIdentity.failed')) }
    finally { setBusy(false) }
  }

  return <><section className="panel tenant-form-page">
    <h2>{t('tenantIdentity.title')}</h2>
    {error && <p className="members-error" role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {!identity && !error && <p>{t('tenantIdentity.loading')}</p>}
    {identity && <>
      <p>{t('tenantIdentity.locked', { code: identity.code, opening: t(`tenantIdentity.openings.${identity.opening}`), isolation: t('tenantIdentity.shared') })}</p>
      <button className="secondary-button" type="button" disabled={busy || migrationRequested} onClick={async () => {
        setBusy(true); setError('')
        try { await apiRequest(`/api/v1/platform/tenants/${tenantId}/migration-request`, { method: 'POST' }); setMigrationRequested(true) }
        catch (err) { setError(err instanceof Error ? err.message : t('tenantIdentity.failed')) }
        finally { setBusy(false) }
      }}>{t(migrationRequested ? 'tenantIdentity.migrationRequested' : 'tenantIdentity.requestMigration')}</button>
      <p>{t('tenantIdentity.contract', { start: identity.contract_start ?? '—', end: identity.contract_end ?? '—' })}</p>
      <form onSubmit={(event) => { event.preventDefault(); void save('profile', { country, company_size: size, customer_success_id: ownerId || null }, 'PATCH') }}>
        <div className="tenant-create-form">
          <label>{t('tenantIdentity.customerSuccess')}<select value={ownerId} onChange={(event) => setOwnerId(event.target.value)}><option value="">—</option>{identity.customer_success_id && !owners.some((item) => item.id === identity.customer_success_id) && <option value={identity.customer_success_id} disabled>{t('tenantIdentity.ownerUnavailable')}</option>}{owners.map((item) => <option key={item.id} value={item.id}>{item.name} · {item.email}</option>)}</select></label>
          <label>{t('tenantIdentity.country')}<input maxLength={80} value={country} onChange={(event) => setCountry(event.target.value)} /></label>
          <label>{t('tenantIdentity.size')}<select value={size} onChange={(event) => setSize(event.target.value)}>
            <option value="">—</option>{['1-100', '100-500', '500-1000', '1000-5000', '5000+'].map((item) => <option key={item} value={item}>{item}</option>)}
          </select></label>
        </div>
        <button className="secondary-button" type="submit" disabled={busy}>{t('tenantIdentity.save')}</button>
      </form>
      <h3>{t('tenantIdentity.primary')}</h3>
      <p>{candidates.find((item) => item.id === identity.primary_user_id)?.email ?? t(identity.primary_user_id ? 'tenantIdentity.unavailable' : identity.primary_invitation_id ? 'tenantIdentity.pending' : 'tenantIdentity.missing')}</p>
      {identity.primary_invitation_id && <p role="status">{t('tenantIdentity.invitationPending')}</p>}
      <p>{t('tenantIdentity.transferHint')}</p>
      <form onSubmit={(event) => { event.preventDefault(); void save('primary-admin/transfer', { user_id: target }) }}>
        <label>{t('tenantIdentity.choose')}<select required value={target} onChange={(event) => setTarget(event.target.value)}>
          <option value="">—</option>{candidates.filter((item) => item.id !== identity.primary_user_id).map((item) => <option key={item.id} value={item.id}>{item.name} · {item.email}</option>)}
        </select></label>
        <button className="secondary-button" disabled={busy || !target} type="submit">{t('tenantIdentity.transfer')}</button>
      </form>
      <h3>{t('tenantIdentity.inviteTitle')}</h3>
      <p>{t('tenantIdentity.inviteHint')}</p>
      <form onSubmit={(event) => { event.preventDefault(); void save('primary-admin/invitation', { email, name }) }}>
        <div className="tenant-create-form">
          <label>{t('tenantIdentity.name')}<input required maxLength={120} value={name} onChange={(event) => setName(event.target.value)} /></label>
          <label>{t('tenantIdentity.email')}<input required type="email" value={email} onChange={(event) => setEmail(event.target.value)} /></label>
        </div>
        <button className="secondary-button" disabled={busy} type="submit">{t('tenantIdentity.invite')}</button>
      </form>
    </>}
  </section><TenantContactsPanel tenantId={tenantId} /></>
}
