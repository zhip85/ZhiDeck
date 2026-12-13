import { useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { TOA_MOUNT_API, type Binding } from './toaBinding'
import { ToAOperationAudit } from './ToAOperationAudit'
import { ToAMetricsOverview } from './ToAMetricsOverview'
import './app-management.css'

export function ToAApplicationPage({
  tenantId, binding, editable, onSaved,
}: {
  tenantId: string
  binding: Binding
  editable: boolean
  onSaved: (binding: Binding) => void
}) {
  const { t } = useTranslation(['settings', 'common'])
  const [institutionId, setInstitutionId] = useState(binding.institution_id ?? '')
  const [bearer, setBearer] = useState('')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState('')
  const dirty = institutionId !== (binding.institution_id ?? '') || bearer.length > 0

  useEffect(() => {
    if (!dirty) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (saving) return
    setSaving(true)
    setSaved(false)
    setError('')
    try {
      const updated = await apiRequest<Binding>(TOA_MOUNT_API, {
        method: 'PUT',
        body: JSON.stringify({ institution_id: institutionId, service_bearer: bearer, row_version: binding.row_version }),
      }, tenantId)
      setInstitutionId(updated.institution_id ?? '')
      setBearer('')
      onSaved(updated)
      setSaved(true)
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : t('common:requestFailed'))
    } finally {
      setSaving(false)
    }
  }

  return <div className="settings-page">
    <header className="page-heading">
      <h1>{t('toa.title')}</h1>
    </header>
    {binding.institution_id && <ToAOperationAudit key={binding.row_version} tenantId={tenantId} />}
    <ToAMetricsOverview key={binding.row_version} tenantId={tenantId} bound={binding.institution_id !== null} />
    <section className="panel toa-panel">
      <h2>{t('toa.binding')}</h2>
      <p>{binding.institution_id
        ? t('toa.bound', { institution: binding.institution_id })
        : t('toa.unbound')}</p>
      {editable && <form className="toa-form" autoComplete="off" onSubmit={(event) => void submit(event)}>
        <label htmlFor="toa-institution">{t('toa.institution')}</label>
        <input id="toa-institution" value={institutionId} maxLength={120} required disabled={saving}
          onChange={(event) => { setInstitutionId(event.target.value); setSaved(false) }} />
        <label htmlFor="toa-bearer">{t('toa.bearer')}</label>
        <input id="toa-bearer" type="password" autoComplete="new-password" spellCheck={false} value={bearer}
          aria-describedby="toa-bearer-hint" maxLength={2041} required disabled={saving}
          onChange={(event) => { setBearer(event.target.value); setSaved(false) }} />
        <small id="toa-bearer-hint">{t('toa.bearerHelp')}</small>
        {error && <p className="form-error" role="alert">{error}</p>}
        {saved && <p role="status">{t('toa.saved')}</p>}
        <button type="submit" className="primary-button" disabled={saving || !bearer || !institutionId.trim()}>
          {saving ? t('toa.saving') : t('toa.save')}
        </button>
      </form>}
    </section>
  </div>
}
