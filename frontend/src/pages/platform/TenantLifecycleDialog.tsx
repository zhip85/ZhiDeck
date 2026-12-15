import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { X } from 'lucide-react'
import { apiRequest } from '../../api'
import { useDialogFocus } from '../../components/useDialogFocus'
import { enumLabel } from '../../i18n'
import type { PlatformTenant } from '../../types'

export function TenantLifecycleDialog({ tenant, onClose, onSaved }: {
  tenant: PlatformTenant
  onClose: () => void
  onSaved: (result: { tenant: PlatformTenant; operation: unknown }) => void
}) {
  const { t } = useTranslation('platform')
  const [action, setAction] = useState(tenant.available_actions[0]?.action ?? '')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const selected = tenant.available_actions.find((option) => option.action === action)
  const dangerous = selected && ['suspend', 'schedule_deletion', 'delete_permanently'].includes(selected.action)
  const close = () => { if (!busy) onClose() }
  const dialogRef = useDialogFocus<HTMLFormElement>(close)

  return (
    <div className="modal-backdrop" role="presentation" onClick={close}>
      <form
        ref={dialogRef}
        className="create-modal lifecycle-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="tenant-lifecycle-title"
        aria-describedby="tenant-lifecycle-description"
        tabIndex={-1}
        onClick={(event) => event.stopPropagation()}
        onSubmit={async (event) => {
          event.preventDefault()
          if (busy || !selected || (selected.requires_review && !reason.trim())) return
          setBusy(true)
          setError('')
          try {
            const result = await apiRequest<{ tenant: PlatformTenant; operation: unknown }>(
              `/api/v1/platform/tenants/${tenant.id}/lifecycle`,
              { method: 'POST', body: JSON.stringify({ action, reason }) },
            )
            onSaved(result)
          } catch (err) {
            setError(err instanceof Error ? err.message : t('tenantCompletion.actionFailed'))
          } finally {
            setBusy(false)
          }
        }}
      >
        <button className="modal-close" type="button" disabled={busy} aria-label={t('tenantUi.close')} onClick={close}><X size={18} /></button>
        <h2 id="tenant-lifecycle-title">{t('tenantCompletion.lifecycleAction')}</h2>
        <label>
          {t('tenantCompletion.chooseAnAction')}
          <select disabled={busy} required value={action} onChange={(event) => setAction(event.target.value)}>
            {tenant.available_actions.map((option) => (
              <option key={option.action} value={option.action}>
                {t(`tenantUi.actions.${option.action}`, { defaultValue: option.label })}
              </option>
            ))}
          </select>
        </label>
        <p id="tenant-lifecycle-description">
          {tenant.name} · {enumLabel('tenantStatus', tenant.status)} → {selected ? enumLabel('tenantStatus', selected.to_status) : '—'}
          {selected?.requires_review && <><br />{t('tenantUi.reviewRequired')}</>}
        </p>
        <label>
          {t('tenantUi.reason')}{selected?.requires_review && <span className="required-mark"> *</span>}
          <textarea disabled={busy} maxLength={500} required={selected?.requires_review} rows={3} value={reason} onChange={(event) => setReason(event.target.value)} />
        </label>
        {error && <p className="members-error" role="alert">{error}</p>}
        <button className={dangerous ? 'primary-button danger-button' : 'primary-button'} disabled={busy || !selected || (selected.requires_review && !reason.trim())} type="submit">
          {busy ? t('tenantUi.submitting') : selected?.requires_review ? t('tenantUi.submitForReview') : t('tenantCompletion.confirmAction')}
        </button>
      </form>
    </div>
  )
}
