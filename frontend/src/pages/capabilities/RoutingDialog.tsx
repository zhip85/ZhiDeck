import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import type { ApprovalMode, RegistryEntry, ToolStat } from './types'

const RETRY_ON = ['network', 'timeout', '5xx', '429'] as const
const MAX_EXAMPLES = 10
const MAX_INTENT = 500
// What a good intent description says depends on what the capability is: a knowledge base is a topic area, a Skill a procedure.
const GUIDE_KINDS = ['kb', 'skill', 'agent'] as const

type AnswerMode = 'plan' | 'direct' | 'direct_raw'

/** What the runtime really does with the two direct-call flags (so the dialog only offers what has an effect):
 * a knowledge base is never called directly (only a high-score FAQ answers on its own); a write always goes through the agent and
 * the user's confirmation; a Dify flow's answer is always returned as is; a sub-agent is delegated to, its result is composed. */
function answerModes(entry: RegistryEntry): { fixed?: 'kb' | 'write'; modes: AnswerMode[]; note?: 'dify' } {
  if (entry.kind === 'kb') return { fixed: 'kb', modes: [] }
  if (entry.writes) return { fixed: 'write', modes: [] }
  if (entry.kind === 'dify_chatflow' || entry.kind === 'dify_workflow') return { modes: ['plan', 'direct'], note: 'dify' }
  if (entry.kind === 'agent') return { modes: ['plan', 'direct'] }
  return { modes: ['plan', 'direct', 'direct_raw'] }
}

/** Intent and routing settings of one capability (the T-160 fields, set on the capability's own page since T-175): the intent
 * description and examples that recall and the L2 router work from, direct calls (path A), timeout and retry. A desktop dialog:
 * what the router reads on the left, how the call behaves on the right. */
export function RoutingDialog({ entry, canEdit, tenantId, onClose, onSaved }: { entry: RegistryEntry; canEdit: boolean; tenantId: string; onClose: () => void; onSaved: () => void }) {
  const { t } = useTranslation('capabilities')
  const [intent, setIntent] = useState(entry.intent_description)
  const [examples, setExamples] = useState(entry.intent_examples.join('\n'))
  // One choice instead of two checkboxes: who answers once the capability is recognised.
  const [mode, setMode] = useState<AnswerMode>(entry.direct_enabled ? (entry.direct_output ? 'direct_raw' : 'direct') : 'plan')
  const [approval, setApproval] = useState<ApprovalMode>(entry.approval_mode ?? 'none')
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
  const guide = (GUIDE_KINDS as readonly string[]).includes(entry.kind) ? entry.kind : 'default'
  const template = t(`routing.guide.${guide}.template`, { name: entry.name })
  const canUseDescription = Boolean(entry.description) && entry.description !== intent
  const choices = answerModes(entry)
  const choosable = choices.modes.length > 0
  // Only the three-way choice for plain tools sets "return as is"; for the others the stored value is kept.
  const directEnabled = choosable ? mode !== 'plan' : entry.direct_enabled
  const directOutput = choosable && choices.modes.includes('direct_raw') ? mode === 'direct_raw' : entry.direct_output
  // A Dify flow has no “composed by a model” variant: a direct call always returns its answer as is.
  const modeKey = (value: AnswerMode, part: 'title' | 'desc' = 'title') => `routing.mode.${value === 'direct' && choices.note === 'dify' ? 'direct_dify' : value}.${part}`
  const hasCustomPolicy = entry.timeout_ms !== null || Boolean(entry.retry)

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
          intent_description: intent.trim(), intent_examples: lines, direct_enabled: directEnabled, direct_output: directEnabled && directOutput,
          approval_mode: approval,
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
      <form aria-label={entry.name} className="create-modal routing-dialog" onClick={(event) => event.stopPropagation()} onSubmit={(event) => void save(event)} role="dialog">
        <button aria-label={t('registry.dialog.cancel')} className="modal-close" onClick={onClose} type="button"><X size={18} /></button>
        <header className="routing-dialog-head">
          <h2>{t('registry.dialog.title', { name: entry.name })}</h2>
          <span className="flows-tag">{t(`routing.kind.${entry.kind}`)}</span>
          {entry.status !== 'available' && <span className="flows-tag">{t(`registry.status.${entry.status}`)}</span>}
        </header>
        <p className="routing-dialog-note">{t('registry.dialog.source')}</p>
        {entry.unstable && <p className="form-error" role="status">{t('registry.unstableHint')}</p>}
        <p className="routing-dialog-stats">{stat ? t('registry.dialog.stats', { calls: stat.calls, rate: Math.round(stat.success_rate * 100), ms: stat.avg_ms, retries: stat.retries, opened: stat.circuit_opened }) : t('registry.dialog.noStats')}</p>

        <fieldset className="routing-dialog-body" disabled={!canEdit || saving}>
          <section className="routing-column">
            <h3>{t('routing.sectionIntent')}</h3>
            <div className="routing-guide">
              <p>{t(`routing.guide.${guide}.hint`)}</p>
              {canEdit && (
                <div className="routing-guide-actions">
                  {canUseDescription && <button className="text-button" onClick={() => setIntent(entry.description.slice(0, MAX_INTENT))} type="button">{t('routing.useDescription')}</button>}
                  <button className="text-button" onClick={() => setIntent(template.slice(0, MAX_INTENT))} type="button">{t('routing.useTemplate')}</button>
                </div>
              )}
            </div>
            <label className="kb-field">
              <span>{t('registry.dialog.intent')}<small className="routing-count">{intent.length}/{MAX_INTENT}</small></span>
              <textarea maxLength={MAX_INTENT} onChange={(event) => setIntent(event.target.value)} placeholder={t(`routing.guide.${guide}.placeholder`)} rows={5} value={intent} />
              <small>{t('registry.dialog.intentHint')}</small>
            </label>
            <label className="kb-field">
              <span>{t('registry.dialog.examples')}<small className={tooMany ? 'routing-count form-error' : 'routing-count'}>{lines.length}/{MAX_EXAMPLES}</small></span>
              <textarea onChange={(event) => setExamples(event.target.value)} placeholder={t(`routing.guide.${guide}.examples`)} rows={6} value={examples} />
              <small>{t('registry.dialog.examplesHint', { max: MAX_EXAMPLES })}</small>
            </label>
          </section>

          <section className="routing-column">
            <h3>{t('routing.sectionCall')}</h3>
            {choices.fixed ? (
              <p className="routing-guide-note">{t(`routing.notes.${choices.fixed}`)}</p>
            ) : (
              <div className="routing-modes" role="radiogroup" aria-label={t('routing.sectionCall')}>
                {choices.modes.map((value) => (
                  <label className={mode === value ? 'selected' : ''} key={value}>
                    <input checked={mode === value} name="answer-mode" onChange={() => setMode(value)} type="radio" />
                    <span><strong>{t(modeKey(value))}</strong><small>{t(modeKey(value, 'desc'))}</small></span>
                  </label>
                ))}
              </div>
            )}
            {choices.fixed !== 'kb' && entry.kind !== 'agent' && (
              <label className="kb-field">
                <span>{t('routing.approval.label')}</span>
                <select onChange={(event) => setApproval(event.target.value as ApprovalMode)} value={approval}>
                  <option value="none">{t('routing.approval.none')}</option>
                  <option value="writes">{t('routing.approval.writes')}</option>
                  <option value="always">{t('routing.approval.always')}</option>
                </select>
                <small>{t('routing.approval.hint')}</small>
              </label>
            )}
            {choices.fixed !== 'kb' && (
              <details className="routing-advanced" open={hasCustomPolicy}>
                <summary>{t('routing.advanced')}</summary>
                <p className="routing-guide-note">{t('routing.advancedHint')}</p>
                <label className="kb-field"><span>{t('registry.dialog.timeout')}</span><input inputMode="numeric" onChange={(event) => setTimeoutMs(event.target.value.replace(/\D/g, ''))} placeholder={String(entry.policy.timeout_ms)} value={timeout} /><small>{t('registry.dialog.timeoutHint', { default: entry.policy.timeout_ms })}</small></label>
                <div className="routing-pair">
                  <label className="kb-field"><span>{t('registry.dialog.attempts')}</span><input max={5} min={1} onChange={(event) => setAttempts(event.target.value)} type="number" value={attempts} /></label>
                  <label className="kb-field"><span>{t('registry.dialog.backoff')}</span><input min={0} onChange={(event) => setBackoff(event.target.value)} type="number" value={backoff} /></label>
                </div>
                <div className="kb-field">
                  <span>{t('registry.dialog.retryOn')}</span>
                  <div className="routing-checks">
                    {RETRY_ON.map((value) => (
                      <label key={value}>
                        <input checked={retryOn.includes(value)} onChange={(event) => setRetryOn(event.target.checked ? [...retryOn, value] : retryOn.filter((item) => item !== value))} type="checkbox" />
                        {t(`registry.dialog.retryOnItem.${value}`)}
                      </label>
                    ))}
                  </div>
                  <small>{t('registry.dialog.retryHint')}</small>
                </div>
              </details>
            )}
          </section>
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
