import { useEffect, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import './workbench.css'
import { ApiRequestError, apiRequest } from '../../api'
import { ConfirmDialog } from '../../components/ConfirmDialog'

type PolicyDocument = {
  allowed_directories: string[]
  allowed_actions: string[]
  max_confirm_level: string
  offline_allowed: boolean
}
type PolicyRow = { document: PolicyDocument; row_version: number }

const ACTIONS = ['file.read', 'file.write', 'file.delete', 'command.exec']
const EMPTY_POLICY: PolicyRow = {
  row_version: 0,
  document: { allowed_directories: [], allowed_actions: [], max_confirm_level: 'L3', offline_allowed: false },
}

export function WorkbenchPolicyPanel({ tenantId, editable, platform = false }: {
  tenantId: string
  platform?: boolean
  editable: boolean
}) {
  const { t } = useTranslation('platform')
  const directoryHintId = useId()
  const endpoint = platform ? `/api/v1/platform/workbench/policy-ceilings/${tenantId}` : '/api/v1/workbench/policy'
  const requestTenant = platform ? undefined : tenantId
  const [row, setRow] = useState<PolicyRow>()
  const [draft, setDraft] = useState(EMPTY_POLICY.document)
  const [directories, setDirectories] = useState('')
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [revision, setRevision] = useState(0)
  const dirty = row !== undefined && (draft !== row.document || directories !== row.document.allowed_directories.join('\n'))

  useEffect(() => {
    const controller = new AbortController()
    apiRequest<PolicyRow>(endpoint, { signal: controller.signal }, requestTenant)
      .catch((reason: Error) => {
        if (platform && reason instanceof ApiRequestError && reason.status === 404) return EMPTY_POLICY
        throw reason
      }).then((value) => {
        if (controller.signal.aborted) return
        setRow(value)
        setDraft(value.document)
        setDirectories(value.document.allowed_directories.join('\n'))
      }).catch((reason: Error) => {
        if (!controller.signal.aborted) setError(reason.message)
      })
    return () => controller.abort()
  }, [endpoint, platform, requestTenant, revision])

  useEffect(() => {
    if (!dirty) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  async function save() {
    if (!row) return
    const value = await apiRequest<PolicyRow>(endpoint, {
      method: 'PUT',
      body: JSON.stringify({
        document: { ...draft, allowed_directories: directories.split('\n').map((line) => line.trim()).filter(Boolean) },
        row_version: row.row_version || undefined,
      }),
    }, requestTenant)
    setRow(value)
    setDraft(value.document)
    setDirectories(value.document.allowed_directories.join('\n'))
    setError('')
    setSaved(true)
    setConfirm(false)
  }

  return <section className="panel workbench-panel">
    <h2>{t(platform ? 'workbench.ceiling' : 'workbench.policy')}</h2>
    <p>{t(platform ? 'workbench.ceilingIntro' : 'workbench.policyIntro')}</p>
    {row?.row_version === 0 && <p>{t(platform ? 'workbench.ceilingUnset' : 'workbench.policyUnset')}</p>}
    {row && <form className="workbench-form" onSubmit={(event) => { event.preventDefault(); setSaved(false); setConfirm(true) }}>
      <label>{t('workbench.directories')}
        <textarea rows={4} value={directories} readOnly={!editable} aria-describedby={directoryHintId}
          onChange={(event) => { setDirectories(event.target.value); setSaved(false) }} />
      </label>
      <p id={directoryHintId} className="wizard-muted">{t('workbench.directoryHint')}</p>
      <fieldset disabled={!editable}>
        <legend>{t('workbench.actionsLabel')}</legend>
        {ACTIONS.map((action) => <div key={action}><label>
          <input type="checkbox" checked={draft.allowed_actions.includes(action)} onChange={(event) => {
            const allowed_actions = event.target.checked ? [...draft.allowed_actions, action] : draft.allowed_actions.filter((entry) => entry !== action)
            setDraft({ ...draft, allowed_actions })
            setSaved(false)
          }} /> {t(`workbench.actions.${action.replace('.', '_')}`)}
        </label></div>)}
      </fieldset>
      <label>{t('workbench.confirmationLevel')}
        <select disabled={!editable} value={draft.max_confirm_level} onChange={(event) => {
          setDraft({ ...draft, max_confirm_level: event.target.value }); setSaved(false)
        }}>
          {['L0', 'L1', 'L2', 'L3'].map((value) => <option key={value}>{value}</option>)}
        </select>
      </label>
      <p className="wizard-muted">{t('workbench.offlineUnavailable')}</p>
      {editable && <div className="workbench-form-actions">
        <button type="submit" className="primary-button" disabled={!dirty || confirm}>{t('workbench.save')}</button>
        <button type="button" className="secondary-button" onClick={() => { setError(''); setRevision((value) => value + 1) }}>{t('workbench.reload')}</button>
        <span role="status">{dirty ? t('workbench.unsaved') : saved ? t('workbench.saved') : ''}</span>
      </div>}
    </form>}
    {!row && !error && <p role="status">{t('workbench.loading')}</p>}
    {error && <p role="alert" className="form-error">{error}</p>}
    {!row && error && <button type="button" className="secondary-button" onClick={() => { setError(''); setRevision((value) => value + 1) }}>{t('workbench.retry')}</button>}
    {confirm && <ConfirmDialog title={t('workbench.confirmPolicy')} body={t('workbench.confirmPolicyBody')}
      confirmLabel={t('workbench.save')} onConfirm={save} onCancel={() => setConfirm(false)} />}
  </section>
}
