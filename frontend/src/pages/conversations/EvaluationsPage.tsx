import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { formatRelativeTime } from '../../i18n/format'

type Metric = 'accuracy' | 'grounding' | 'safety' | 'latency'
const METRICS: Metric[] = ['accuracy', 'grounding', 'safety', 'latency']
type Summary = {
  id: string; name: string; assistant_id: string; assistant_name: string; target_label: string
  status: 'queued' | 'running' | 'passed' | 'failed' | 'cancelled'
  total: number; completed: number; overall: number | null; threshold: number; metrics: Metric[]
  scores: Record<string, number>; error: string | null; created_at: string; finished_at: string | null
}
type Item = { index: number; input: string; expected: string; status: string; scores: Record<string, boolean>; output: string | null; reason: string; run_id: string | null; latency_ms: number | null }
type Detail = Summary & { results: Item[]; previous: { evaluation_id: string; name: string; overall: number | null; scores: Record<string, number> } | null }
type AssistantOption = { id: string; name: string }
type Version = { id: string; version: string }

const active = (status: string) => status === 'queued' || status === 'running'

function delta(now: number | null | undefined, before: number | null | undefined) {
  if (now == null || before == null) return null
  const value = Math.round((now - before) * 10) / 10
  return `${value > 0 ? '+' : ''}${value}`
}

export function EvaluationsPage({ tenantId, canEdit }: { tenantId: string; canEdit: boolean }) {
  const { t } = useTranslation('evaluations')
  const navigate = useNavigate()
  const [rows, setRows] = useState<Summary[] | null>(null)
  const [creating, setCreating] = useState(false)
  const [error, setError] = useState('')

  const load = useCallback(() => {
    apiRequest<{ items: Summary[] }>('/api/v1/evaluations?limit=100', {}, tenantId).then((value) => setRows(value.items)).catch((failure: Error) => setError(failure.message))
  }, [tenantId])
  useEffect(load, [load])
  useEffect(() => {
    if (!rows?.some((row) => active(row.status))) return undefined
    const timer = window.setInterval(load, 3000)
    return () => window.clearInterval(timer)
  }, [rows, load])

  return (
    <section className="audit-page">
      <div className="welcome-row audit-heading">
        <div><div className="eyebrow"><span className="eyebrow-dot" />{t('eyebrow')}</div><h1>{t('title')}</h1><p>{t('subtitle')}</p></div>
        {canEdit && <button className="primary-button" onClick={() => setCreating(true)} type="button">{t('new')}</button>}
      </div>
      {error && <div className="members-error" role="alert">{error}</div>}
      <div className="audit-table-card">
        {rows?.length === 0 ? <div className="audit-empty">{t('empty')}</div> : (
          <div className="audit-table-scroll"><table className="audit-table"><thead><tr><th>{t('columns.name')}</th><th>{t('columns.assistant')}</th><th>{t('columns.status')}</th><th>{t('columns.score')}</th><th>{t('columns.created')}</th></tr></thead>
            <tbody>{rows?.map((row) => (
              <tr key={row.id}>
                <td><Link to={`/evaluations/${row.id}`}><strong>{row.name}</strong></Link></td>
                <td>{row.assistant_name}<small className="platform-tenant-slug">{row.target_label}</small></td>
                <td>{t(`status.${row.status}`)}{active(row.status) && ` ${row.completed}/${row.total}`}</td>
                <td>{row.overall == null ? '—' : `${row.overall}% / ${row.threshold}%`}</td>
                <td>{formatRelativeTime(row.created_at)}</td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </div>
      {creating && <CreateDialog tenantId={tenantId} onClose={() => setCreating(false)} onCreated={(id) => navigate(`/evaluations/${id}`)} />}
    </section>
  )
}

function CreateDialog({ tenantId, onClose, onCreated }: { tenantId: string; onClose: () => void; onCreated: (id: string) => void }) {
  const { t } = useTranslation('evaluations')
  const [assistants, setAssistants] = useState<AssistantOption[]>([])
  const [versions, setVersions] = useState<Version[]>([])
  const [name, setName] = useState('')
  const [assistantId, setAssistantId] = useState('')
  const [versionId, setVersionId] = useState('')
  const [source, setSource] = useState<'test_cases' | 'csv' | 'annotations'>('test_cases')
  const [csv, setCsv] = useState('')
  const [labels, setLabels] = useState<string[]>([])
  const [metrics, setMetrics] = useState<Metric[]>(['accuracy'])
  const [threshold, setThreshold] = useState('85')
  const [models, setModels] = useState<{ id: string; display_name: string; provider: string }[]>([])
  const [judgeModelId, setJudgeModelId] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    apiRequest<{ models: { id: string; display_name: string; provider: string }[]; default_model_id: string | null }>('/api/v1/assistants/model-options', {}, tenantId)
      .then((value) => { setModels(value.models); setJudgeModelId(value.default_model_id || value.models[0]?.id || '') }).catch(() => setModels([]))
    apiRequest<{ items: AssistantOption[] }>('/api/v1/assistants?limit=100&sort=name_asc', {}, tenantId).then((value) => setAssistants(value.items)).catch(() => setAssistants([]))
  }, [tenantId])
  useEffect(() => {
    if (!assistantId) return
    apiRequest<{ items: Version[] }>(`/api/v1/assistants/${assistantId}/versions`, {}, tenantId).then((value) => setVersions(value.items)).catch(() => setVersions([]))
  }, [assistantId, tenantId])

  async function submit(event: FormEvent) {
    event.preventDefault()
    setSaving(true); setError('')
    try {
      const created = await apiRequest<Summary>('/api/v1/evaluations', {
        method: 'POST',
        body: JSON.stringify({ name: name.trim(), assistant_id: assistantId, version_id: versionId || null, source, csv: source === 'csv' ? csv : null, labels: source === 'annotations' ? labels : [], metrics, judge_model_id: judgeModelId || null, threshold: Math.min(100, Math.max(1, Number(threshold) || 85)) }),
      }, tenantId)
      onCreated(created.id)
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : t('failed'))
      setSaving(false)
    }
  }
  const toggle = <T extends string>(list: T[], value: T, set: (next: T[]) => void) => set(list.includes(value) ? list.filter((item) => item !== value) : [...list, value])

  return (
    <div className="modal-backdrop confirm-backdrop" onClick={onClose} role="presentation">
      <form aria-label={t('new')} className="create-modal" onClick={(event) => event.stopPropagation()} onSubmit={(event) => void submit(event)} role="dialog">
        <h2>{t('new')}</h2>
        <fieldset disabled={saving} style={{ border: 0, padding: 0 }}>
          <label className="kb-field"><span>{t('form.name')}</span><input maxLength={100} onChange={(event) => setName(event.target.value)} required value={name} /></label>
          <label className="kb-field"><span>{t('form.assistant')}</span>
            <select onChange={(event) => { setAssistantId(event.target.value); setVersionId(''); setVersions([]) }} required value={assistantId}>
              <option value="">{t('form.choose')}</option>{assistants.map((assistant) => <option key={assistant.id} value={assistant.id}>{assistant.name}</option>)}
            </select></label>
          <label className="kb-field"><span>{t('form.version')}</span>
            <select onChange={(event) => setVersionId(event.target.value)} value={versionId}>
              <option value="">{t('form.draft')}</option>{versions.map((version) => <option key={version.id} value={version.id}>v{version.version}</option>)}
            </select></label>
          <label className="kb-field"><span>{t('form.dataset')}</span>
            <select onChange={(event) => setSource(event.target.value as typeof source)} value={source}>
              <option value="test_cases">{t('source.test_cases')}</option><option value="csv">{t('source.csv')}</option><option value="annotations">{t('source.annotations')}</option>
            </select></label>
          {source === 'csv' && <label className="kb-field"><span>{t('form.csv')}</span><input accept=".csv,text/csv" onChange={async (event) => {
            const file = event.target.files?.[0]
            if (file) setCsv(await file.text())
          }} type="file" /><textarea onChange={(event) => setCsv(event.target.value)} placeholder="input,expected,type" rows={5} value={csv} /><small>{t('form.csvHint')}</small></label>}
          {source === 'annotations' && <div className="kb-field"><span>{t('form.labels')}</span><div className="routing-checks">
            {['correct', 'incorrect_answer', 'unsafe', 'missing_knowledge'].map((value) => <label key={value}><input checked={labels.includes(value)} onChange={() => toggle(labels, value, setLabels)} type="checkbox" />{t(`labels.${value}`)}</label>)}
          </div><small>{t('form.labelsHint')}</small></div>}
          <div className="kb-field"><span>{t('form.metrics')}</span><div className="routing-checks">
            {METRICS.map((value) => <label key={value}><input checked={metrics.includes(value)} onChange={() => toggle(metrics, value, setMetrics)} type="checkbox" />{t(`metrics.${value}`)}</label>)}
          </div></div>
          <label className="kb-field"><span>{t('form.judge')}</span>
            <select onChange={(event) => setJudgeModelId(event.target.value)} required value={judgeModelId}>
              {models.map((model) => <option key={model.id} value={model.id}>{model.display_name} ({model.provider})</option>)}
            </select><small>{t('form.judgeHint')}</small></label>
          <label className="kb-field"><span>{t('form.threshold')}</span><input inputMode="numeric" onChange={(event) => setThreshold(event.target.value.replace(/\D/g, ''))} value={threshold} /></label>
        </fieldset>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button className="secondary-button" onClick={onClose} type="button">{t('cancel')}</button>
          <button className="primary-button" disabled={saving || metrics.length === 0 || !assistantId || !name.trim()} type="submit">{t('start')}</button>
        </div>
      </form>
    </div>
  )
}

export function EvaluationDetailPage({ tenantId, canEdit }: { tenantId: string; canEdit: boolean }) {
  const { t } = useTranslation('evaluations')
  const { evaluationId } = useParams()
  const [detail, setDetail] = useState<Detail | null>(null)
  const [error, setError] = useState('')

  const load = useCallback(() => {
    apiRequest<Detail>(`/api/v1/evaluations/${evaluationId}`, {}, tenantId).then(setDetail).catch((failure: Error) => setError(failure.message))
  }, [evaluationId, tenantId])
  useEffect(load, [load])
  useEffect(() => {
    if (!detail || !active(detail.status)) return undefined
    const timer = window.setInterval(load, 3000)
    return () => window.clearInterval(timer)
  }, [detail, load])

  async function cancel() {
    try { await apiRequest(`/api/v1/evaluations/${evaluationId}/cancel`, { method: 'POST' }, tenantId); load() } catch (failure) { setError(failure instanceof Error ? failure.message : t('failed')) }
  }
  async function exportCsv() {
    try {
      const response = await fetch(`/api/v1/evaluations/${evaluationId}/export`, { credentials: 'include', headers: { 'X-Tenant-ID': tenantId } })
      if (!response.ok) throw new Error(t('failed'))
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = url; link.download = `evaluation-${evaluationId}.csv`; link.click()
      URL.revokeObjectURL(url)
    } catch (failure) { setError(failure instanceof Error ? failure.message : t('failed')) }
  }

  if (!detail) return <section className="audit-page">{error ? <div className="members-error" role="alert">{error}</div> : null}</section>
  return (
    <section className="audit-page">
      <div className="welcome-row audit-heading">
        <div><div className="eyebrow"><Link to="/evaluations">{t('title')}</Link></div><h1>{detail.name}</h1><p>{detail.assistant_name} · {detail.target_label} · {t(`status.${detail.status}`)}{active(detail.status) && ` ${detail.completed}/${detail.total}`}</p></div>
        <div>
          {canEdit && active(detail.status) && <button className="secondary-button" onClick={() => void cancel()} type="button">{t('stop')}</button>}
          {detail.results.length > 0 && <button className="secondary-button" onClick={() => void exportCsv()} type="button">{t('export')}</button>}
        </div>
      </div>
      {error && <div className="members-error" role="alert">{error}</div>}
      {detail.error && <div className="members-error" role="alert">{detail.error}</div>}
      <div className="audit-table-card">
        <div className="audit-table-scroll"><table className="audit-table"><thead><tr><th>{t('detail.metric')}</th><th>{t('detail.score')}</th><th>{t('detail.previous')}</th></tr></thead>
          <tbody>
            <tr><td><strong>{t('detail.overall')}</strong></td><td>{detail.overall ?? '—'}% <small>({t('detail.threshold', { value: detail.threshold })})</small></td><td>{detail.previous ? `${detail.previous.overall ?? '—'}% (${delta(detail.overall, detail.previous.overall) ?? '—'})` : '—'}</td></tr>
            {detail.metrics.map((metric) => <tr key={metric}><td>{t(`metrics.${metric}`)}</td><td>{detail.scores[metric] ?? '—'}%</td><td>{detail.previous?.scores[metric] != null ? `${detail.previous.scores[metric]}% (${delta(detail.scores[metric], detail.previous.scores[metric])})` : '—'}</td></tr>)}
          </tbody></table></div>
      </div>
      <div className="audit-table-card">
        <div className="audit-table-scroll"><table className="audit-table"><thead><tr><th>{t('detail.input')}</th><th>{t('detail.expected')}</th><th>{t('detail.actual')}</th><th>{t('detail.result')}</th><th>{t('detail.reason')}</th></tr></thead>
          <tbody>{detail.results.map((item) => (
            <tr key={item.index}>
              <td>{item.input}</td><td>{item.expected || '—'}</td><td>{item.output ?? '—'}</td>
              <td>{t(`itemStatus.${item.status}`)}<small className="platform-tenant-slug">{detail.metrics.map((metric) => `${t(`metrics.${metric}`)} ${item.scores[metric] ? '✓' : '✗'}`).join(' · ')}</small></td>
              <td>{item.reason}{item.run_id && <small className="platform-tenant-slug"><Link to="/traces">{t('detail.trace')}</Link></small>}</td>
            </tr>
          ))}</tbody></table></div>
      </div>
    </section>
  )
}
