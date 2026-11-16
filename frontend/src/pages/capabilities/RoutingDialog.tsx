import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import type { RegistryEntry, ToolStat } from './types'

const RETRY_ON = ['network', 'timeout', '5xx', '429'] as const
const MAX_EXAMPLES = 10

/** Intent and routing settings of one capability (the T-160 fields, set on the capability's own page since T-175): the intent
 * description and examples that recall and the L2 router work from, direct calls (path A), timeout and retry. */
export function RoutingDialog({ entry, canEdit, tenantId, onClose, onSaved }: { entry: RegistryEntry; canEdit: boolean; tenantId: string; onClose: () => void; onSaved: () => void }) {
  const { t } = useTranslation('capabilities')
  const [intent, setIntent] = useState(entry.intent_description)
  const [examples, setExamples] = useState(entry.intent_examples.join('\n'))
  const [direct, setDirect] = useState(entry.direct_enabled)
  const [directOutput, setDirectOutput] = useState(entry.direct_output)
  const [timeout, setTimeoutMs] = useState(entry.timeout_ms ? String(entry.timeout_ms) : '')
  const [attempts, setAttempts] = useState(String(entry.retry?.max_attempts ?? 1))
  const [backoff, setBackoff] = useState(String(entry.retry?.backoff_ms ?? 0))
  const [retryOn, setRetryOn] = useState<string[]>(entry.retry?.retry_on ?? [])
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [stat, setStat] = useState<ToolStat | null>(null)
  useEffect(() => {
    let active = true
    apiRequest<{ items: ToolStat[] }>('/api/v1/registry/stats?days=7', {}, tenantId).then((data) => active && setStat(data.items.find((item) => item.entry_id === entry.id) ?? null)).catch(() => undefined)
    return () => { active = false }
  }, [entry.id, tenantId])
  const lines = examples.split('\n').map((line) => line.trim()).filter(Boolean)
  const tooMany = lines.length > MAX_EXAMPLES

  async function save(event: FormEvent) {
    event.preventDefault()
    if (tooMany) return
    setSaving(true); setError('')
    const attemptsNumber = Math.min(5, Math.max(1, Number(attempts) || 1))
    const customRetry = attemptsNumber > 1 || retryOn.length > 0 || Number(backoff) > 0
    try {
      await apiRequest(`/api/v1/registry/entries/${entry.id}`, {
        method: 'PUT',
        body: JSON.stringify({
          intent_description: intent.trim(), intent_examples: lines, direct_enabled: direct, direct_output: direct && directOutput,
          timeout_ms: timeout.trim() ? Number(timeout) : null,
          retry: customRetry ? { max_attempts: attemptsNumber, backoff_ms: Math.max(0, Number(backoff) || 0), retry_on: retryOn } : null,
          row_version: entry.row_version,
        }),
      }, tenantId)
      onSaved()
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('actionFailed'))
      setSaving(false)
    }
  }

  return (
    <div className="modal-backdrop confirm-backdrop" onClick={onClose} role="presentation">
      <form aria-label={entry.name} className="create-modal" onClick={(event) => event.stopPropagation()} onSubmit={(event) => void save(event)} role="dialog">
        <h2>{t('registry.dialog.title', { name: entry.name })}</h2>
        <p className="wizard-muted">{t('registry.dialog.source')}</p>
        {entry.unstable && <p className="form-error" role="status">{t('registry.unstableHint')}</p>}
        <p className="wizard-muted">{stat ? t('registry.dialog.stats', { calls: stat.calls, rate: Math.round(stat.success_rate * 100), ms: stat.avg_ms, retries: stat.retries, opened: stat.circuit_opened }) : t('registry.dialog.noStats')}</p>
        <fieldset disabled={!canEdit || saving} style={{ border: 0, padding: 0, margin: 0, display: 'grid', gap: 12 }}>
          <label className="kb-field"><span>{t('registry.dialog.intent')}</span><textarea maxLength={500} onChange={(event) => setIntent(event.target.value)} rows={3} value={intent} /><small>{t('registry.dialog.intentHint')}</small></label>
          <label className="kb-field"><span>{t('registry.dialog.examples')}</span><textarea onChange={(event) => setExamples(event.target.value)} rows={4} value={examples} /><small className={tooMany ? 'form-error' : undefined}>{t('registry.dialog.examplesHint', { max: MAX_EXAMPLES })}</small></label>
          <label className="governance-inherit"><input checked={direct} onChange={(event) => setDirect(event.target.checked)} type="checkbox" /><span><strong>{t('registry.dialog.direct')}</strong><small>{t('registry.dialog.directHint')}</small></span></label>
          <label className="governance-inherit"><input checked={directOutput} disabled={!direct} onChange={(event) => setDirectOutput(event.target.checked)} type="checkbox" /><span><strong>{t('registry.dialog.directOutput')}</strong><small>{t('registry.dialog.directOutputHint')}</small></span></label>
          <label className="kb-field"><span>{t('registry.dialog.timeout')}</span><input inputMode="numeric" onChange={(event) => setTimeoutMs(event.target.value.replace(/\D/g, ''))} placeholder={String(entry.policy.timeout_ms)} value={timeout} /><small>{t('registry.dialog.timeoutHint', { default: entry.policy.timeout_ms })}</small></label>
          <div style={{ display: 'flex', gap: 12 }}>
            <label className="kb-field"><span>{t('registry.dialog.attempts')}</span><input max={5} min={1} onChange={(event) => setAttempts(event.target.value)} type="number" value={attempts} /></label>
            <label className="kb-field"><span>{t('registry.dialog.backoff')}</span><input min={0} onChange={(event) => setBackoff(event.target.value)} type="number" value={backoff} /></label>
          </div>
          <div className="kb-field">
            <span>{t('registry.dialog.retryOn')}</span>
            <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
              {RETRY_ON.map((value) => (
                <label key={value} style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                  <input checked={retryOn.includes(value)} onChange={(event) => setRetryOn(event.target.checked ? [...retryOn, value] : retryOn.filter((item) => item !== value))} type="checkbox" />
                  {t(`registry.dialog.retryOnItem.${value}`)}
                </label>
              ))}
            </div>
            <small>{t('registry.dialog.retryHint')}</small>
          </div>
        </fieldset>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="confirm-actions">
          <button className="secondary-button" onClick={onClose} type="button">{t('registry.dialog.cancel')}</button>
          {canEdit && <button className="primary-button" disabled={saving || tooMany} type="submit">{saving ? t('registry.dialog.saving') : t('registry.dialog.save')}</button>}
        </div>
      </form>
    </div>
  )
}
