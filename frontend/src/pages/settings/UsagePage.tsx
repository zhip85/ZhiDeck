import { useCallback, useState } from 'react'
import type { FormEvent } from 'react'
import { Download } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { SettingsTabs } from './SettingsTabs'
import { UsageOverview } from './UsageOverview'
import { useUsageSummary } from './usageSummary'
import type { UsageSummary } from './usageSummary'

const THRESHOLDS = [50, 80, 100] as const

function today() { return new Date().toISOString().slice(0, 10) }
function monthStart() { return `${today().slice(0, 7)}-01` }

/** Subscription and usage (SET-080–082): this month's points, the 6-month trend, the budget and the CSV export. */
export function UsagePage({ tenantId, canEdit }: { tenantId: string; canEdit: boolean }) {
  const { t } = useTranslation('settings')
  const [notice, setNotice] = useState('')
  const [budgetPoints, setBudgetPoints] = useState('')
  const [thresholds, setThresholds] = useState<number[]>([])
  const [recipients, setRecipients] = useState('')
  const [pause, setPause] = useState(false)
  const [saving, setSaving] = useState(false)
  const [from, setFrom] = useState(monthStart())
  const [to, setTo] = useState(today())
  const [exporting, setExporting] = useState(false)
  const fillBudget = useCallback((result: UsageSummary) => {
    setBudgetPoints(String(result.budget.monthly_points))
    setThresholds(result.budget.thresholds)
    setRecipients(result.budget.recipients.join(', '))
    setPause(result.budget.pause_non_production)
  }, [])
  const { summary, error, setError, reload } = useUsageSummary(tenantId, '/api/v1/tenant/usage', fillBudget)

  async function saveBudget(event: FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError('')
    setNotice('')
    try {
      await apiRequest('/api/v1/tenant/usage/budget', {
        method: 'PUT',
        body: JSON.stringify({
          monthly_points: Number(budgetPoints),
          thresholds,
          recipients: recipients.split(/[,;\s]+/).filter(Boolean),
          pause_non_production: pause,
        }),
      }, tenantId)
      setNotice(t('usage.budget.saved'))
      reload()
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('usage.budget.saveFailed'))
    } finally {
      setSaving(false)
    }
  }

  async function exportCsv() {
    setExporting(true)
    setError('')
    try {
      const response = await fetch(`/api/v1/tenant/usage/export?start=${from}&end=${to}`, {
        credentials: 'same-origin',
        headers: { 'X-Tenant-ID': tenantId },
      })
      if (!response.ok) {
        const payload = await response.json().catch(() => ({}))
        throw new Error(typeof payload.detail === 'string' ? payload.detail : t('usage.exportFailed'))
      }
      const url = URL.createObjectURL(await response.blob())
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = `zhideck-usage-${from}_${to}.csv`
      anchor.click()
      URL.revokeObjectURL(url)
      setNotice(t('usage.exported'))
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('usage.exportFailed'))
    } finally {
      setExporting(false)
    }
  }

  return (
    <section className="settings-page usage-page">
      <SettingsTabs />
      <div className="page-heading"><div><h1>{t('usage.title')}</h1><p>{t('usage.subtitle')}</p></div></div>
      {notice && <p className="assistants-notice" role="status">{notice}</p>}
      {error && <p className="form-error" role="alert">{error}</p>}
      {!summary && !error && <p>{t('usage.loading')}</p>}
      {summary && (
        <>
          <UsageOverview summary={summary} />

          <form className="detail-card usage-budget" onSubmit={(event) => void saveBudget(event)}>
            <h2>{t('usage.budget.title')}</h2>
            <p className="usage-hint">{t('usage.budget.used', { percent: summary.budget.percent_used })}</p>
            <div aria-valuemax={100} aria-valuemin={0} aria-valuenow={Math.min(100, Math.round(summary.budget.percent_used))} className={`usage-meter${summary.budget.percent_used >= 80 ? ' warn' : ''}`} role="progressbar"><i style={{ width: `${Math.min(100, summary.budget.percent_used)}%` }} /></div>
            {summary.budget.paused && <p className="form-error" role="status">{t('usage.budget.paused')}</p>}
            <label>{t('usage.budget.monthly')}
              <input disabled={!canEdit} max={1000000000} min={1} onChange={(event) => setBudgetPoints(event.target.value)} required step={1} type="number" value={budgetPoints} />
            </label>
            <fieldset disabled={!canEdit}><legend>{t('usage.budget.thresholds')}</legend>
              {THRESHOLDS.map((value) => (
                <label className="wizard-radio" key={value}>
                  <input checked={thresholds.includes(value)} onChange={(event) => setThresholds(event.target.checked ? [...thresholds, value].sort((a, b) => a - b) : thresholds.filter((item) => item !== value))} type="checkbox" /> {value}%
                </label>
              ))}
              <small>{t('usage.budget.thresholdsHint')}</small>
            </fieldset>
            <label>{t('usage.budget.recipients')}
              <input disabled={!canEdit} onChange={(event) => setRecipients(event.target.value)} placeholder="ops@example.com, finance@example.com" value={recipients} />
              <small>{t('usage.budget.recipientsHint')}</small>
            </label>
            <label className="wizard-radio">
              <input checked={pause} disabled={!canEdit} onChange={(event) => setPause(event.target.checked)} type="checkbox" /> {t('usage.budget.pause')}
            </label>
            <small>{t('usage.budget.pauseHint')}</small>
            {canEdit
              ? <button className="primary-button" disabled={saving || !budgetPoints} type="submit">{saving ? t('usage.budget.saving') : t('usage.budget.save')}</button>
              : <small>{t('usage.budget.readOnly')}</small>}
          </form>

          <div className="detail-card usage-export">
            <h2>{t('usage.export.title')}</h2>
            <p className="usage-hint">{t('usage.export.hint')}</p>
            <div className="usage-export-row">
              <label>{t('usage.export.from')}<input max={to} onChange={(event) => setFrom(event.target.value)} type="date" value={from} /></label>
              <label>{t('usage.export.to')}<input min={from} onChange={(event) => setTo(event.target.value)} type="date" value={to} /></label>
              <button className="primary-button" disabled={exporting || !from || !to} onClick={() => void exportCsv()} type="button"><Download size={14} /> {exporting ? t('usage.export.exporting') : t('usage.export.action')}</button>
            </div>
          </div>
        </>
      )}
    </section>
  )
}
