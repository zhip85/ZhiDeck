import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useDialogFocus } from './useDialogFocus'

/** Custom confirmation dialog (GLB-044); never use window.confirm. */
export function ConfirmDialog({
  title,
  body,
  confirmLabel,
  cancelLabel,
  danger = false,
  onConfirm,
  onCancel,
}: {
  title: string
  body: string
  confirmLabel?: string
  cancelLabel?: string
  danger?: boolean
  onConfirm: () => Promise<void> | void
  onCancel: () => void
}) {
  const { t } = useTranslation('assistants')
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')
  const dialogRef = useDialogFocus<HTMLDivElement>(() => { if (!working) onCancel() })

  async function confirm() {
    setWorking(true)
    setError('')
    try {
      await onConfirm()
    } catch (failure) {
      // Keep the dialog open with an inline error, so the user can retry or cancel without losing context.
      setError(failure instanceof Error && failure.message ? failure.message : t('confirm.failed'))
    } finally {
      setWorking(false)
    }
  }

  return (
    <div className="modal-backdrop confirm-backdrop" role="presentation" onClick={() => { if (!working) onCancel() }}>
      <div ref={dialogRef} tabIndex={-1} aria-labelledby="confirm-title" aria-modal="true" className="create-modal confirm-dialog" onClick={(event) => event.stopPropagation()} role="alertdialog">
        <h2 id="confirm-title">{title}</h2>
        <p>{body}</p>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="confirm-actions">
          <button className="secondary-button" disabled={working} onClick={onCancel} type="button">{cancelLabel ?? t('confirm.cancel')}</button>
          <button className={danger ? 'primary-button danger-button' : 'primary-button'} disabled={working} onClick={() => void confirm()} type="button">
            {working ? t('confirm.working') : confirmLabel ?? t('confirm.confirm')}
          </button>
        </div>
      </div>
    </div>
  )
}
