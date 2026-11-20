import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { formatRelativeTime } from '../../i18n/format'

type Metric = 'accuracy' | 'grounding' | 'safety' | 'latency' | 'route_accuracy'
type EvaluationMode = 'reply' | 'route'
const METRICS: Metric[] = ['accuracy', 'grounding', 'safety', 'latency']
type Summary = {
  id: string; name: string; assistant_id: string; assistant_name: string; target_label: string
  status: 'queued' | 'running' | 'passed' | 'failed' | 'cancelled'
  total: number; completed: number; overall: number | null; threshold: number; metrics: Metric[]; mode: EvaluationMode
  scores: Record<string, number>; error: string | null; created_at: string; finished_at: string | null
}
type Item = {
  index: number; input: string; expected: string; status: string; scores: Record<string, boolean>; output: string | null
  reason: string; run_id: string | null; latency_ms: number | null; expected_route?: string | null; expected_route_name?: string | null
  predicted_route?: string | null; predicted_route_name?: string | null; confidence?: number | null
}
type RouteAnalysis = {
  target_accuracy: number; recommended_threshold: number | null
  per_route: { route: string; route_name: string; precision: number | null; recall: number | null; support: number }[]
  confusion_matrix: { expected_route: string; expected_route_name: string; predictions: { route: string; route_name: string; count: number }[] }[]
  confidence_distribution: { range: string; count: number }[]
  calibration: { threshold: number; direct_count: number; direct_share: number; direct_accuracy: number | null; false_direct: number }[]
}
type Detail = Summary & {
  results: Item[]; route_model_id: string | null; route_model_name: string | null; route_analysis: RouteAnalysis | null
  previous: { evaluation_id: string; name: string; overall: number | null; scores: Record<string, number> } | null
}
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
                <td>{row.assistant_name}<small className="platform-tenant-slug">{t(`mode.${row.mode}`)} · {row.target_label}</small></td>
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
  const [mode, setMode] = useState<EvaluationMode>('reply')
  const [source, setSource] = useState<'test_cases' | 'csv' | 'annotations'>('test_cases')
  const [csv, setCsv] = useState('')
  const [labels, setLabels] = useState<string[]>([])
  const [metrics, setMetrics] = useState<Metric[]>(['accuracy'])
  const [threshold, setThreshold] = useState('85')
  const [models, setModels] = useState<{ id: string; display_name: string; provider: string }[]>([])
  const [defaultModelId, setDefaultModelId] = useState('')
  const [judgeModelId, setJudgeModelId] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    apiRequest<{ models: { id: string; display_name: string; provider: string }[]; default_model_id: string | null }>('/api/v1/assistants/model-options', {}, tenantId)
      .then((value) => {
        const defaultId = value.default_model_id || value.models[0]?.id || ''
        setModels(value.models)
        setDefaultModelId(defaultId)
        setJudgeModelId(defaultId)
      }).catch(() => setModels([]))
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
        body: JSON.stringify({
          name: name.trim(),
          assistant_id: assistantId,
          version_id: mode === 'reply' ? versionId || null : null,
          mode,
          source: mode === 'route' ? 'test_cases' : source,
          csv: mode === 'reply' && source === 'csv' ? csv : null,
          labels: mode === 'reply' && source === 'annotations' ? labels : [],
          metrics: mode === 'reply' ? metrics : ['accuracy'],
          judge_model_id: mode === 'reply' ? judgeModelId || null : null,
          route_model_id: mode === 'route' ? judgeModelId || null : null,
          threshold: Math.min(100, Math.max(1, Number(threshold) || (mode === 'route' ? 95 : 85))),
        }),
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
          <label className="kb-field"><span>{t('form.mode')}</span>
            <select onChange={(event) => {
              const next = event.target.value as EvaluationMode
              setMode(next)
              setThreshold(next === 'route' ? '95' : '85')
              setJudgeModelId(next === 'route' ? '' : defaultModelId)
              if (next === 'route') setVersionId('')
            }} value={mode}>
              <option value="reply">{t('mode.reply')}</option><option value="route">{t('mode.route')}</option>
            </select>
          </label>
          <label className="kb-field"><span>{t('form.assistant')}</span>
            <select onChange={(event) => { setAssistantId(event.target.value); setVersionId(''); setVersions([]) }} required value={assistantId}>
              <option value="">{t('form.choose')}</option>{assistants.map((assistant) => <option key={assistant.id} value={assistant.id}>{assistant.name}</option>)}
            </select></label>
          {mode === 'reply' && <label className="kb-field"><span>{t('form.version')}</span>
            <select onChange={(event) => setVersionId(event.target.value)} value={versionId}>
              <option value="">{t('form.draft')}</option>{versions.map((version) => <option key={version.id} value={version.id}>v{version.version}</option>)}
            </select></label>}
          {mode === 'reply' && <label className="kb-field"><span>{t('form.dataset')}</span>
            <select onChange={(event) => setSource(event.target.value as typeof source)} value={source}>
              <option value="test_cases">{t('source.test_cases')}</option><option value="csv">{t('source.csv')}</option><option value="annotations">{t('source.annotations')}</option>
            </select></label>}
          {mode === 'reply' && source === 'csv' && <label className="kb-field"><span>{t('form.csv')}</span><input accept=".csv,text/csv" onChange={async (event) => {
            const file = event.target.files?.[0]
            if (file) setCsv(await file.text())
          }} type="file" /><textarea onChange={(event) => setCsv(event.target.value)} placeholder="input,expected,type" rows={5} value={csv} /><small>{t('form.csvHint')}</small></label>}
          {mode === 'reply' && source === 'annotations' && <div className="kb-field"><span>{t('form.labels')}</span><div className="routing-checks">
            {['correct', 'incorrect_answer', 'unsafe', 'missing_knowledge'].map((value) => <label key={value}><input checked={labels.includes(value)} onChange={() => toggle(labels, value, setLabels)} type="checkbox" />{t(`labels.${value}`)}</label>)}
          </div><small>{t('form.labelsHint')}</small></div>}
          {mode === 'reply' && <div className="kb-field"><span>{t('form.metrics')}</span><div className="routing-checks">
            {METRICS.map((value) => <label key={value}><input checked={metrics.includes(value)} onChange={() => toggle(metrics, value, setMetrics)} type="checkbox" />{t(`metrics.${value}`)}</label>)}
          </div></div>}
          {mode === 'route' && <p className="wizard-muted">{t('form.routeDatasetHint')}</p>}
          <label className="kb-field"><span>{mode === 'route' ? t('form.routeModel') : t('form.judge')}</span>
            <select onChange={(event) => setJudgeModelId(event.target.value)} required={mode === 'reply'} value={judgeModelId}>
              {mode === 'route' && <option value="">{t('form.routeModelDefault')}</option>}
              {models.map((model) => <option key={model.id} value={model.id}>{model.display_name} ({model.provider})</option>)}
            </select><small>{mode === 'route' ? t('form.routeModelHint') : t('form.judgeHint')}</small></label>
          <label className="kb-field"><span>{t('form.threshold')}</span><input inputMode="numeric" onChange={(event) => setThreshold(event.target.value.replace(/\D/g, ''))} value={threshold} /></label>
        </fieldset>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button className="secondary-button" onClick={onClose} type="button">{t('cancel')}</button>
          <button className="primary-button" disabled={saving || (mode === 'reply' && metrics.length === 0) || !assistantId || !name.trim()} type="submit">{t('start')}</button>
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
        <div><div className="eyebrow"><Link to="/evaluations">{t('title')}</Link></div><h1>{detail.name}</h1><p>{detail.assistant_name} · {t(`mode.${detail.mode}`)} · {detail.target_label}{detail.mode === 'route' && detail.route_model_name ? ` · ${detail.route_model_name}` : ''} · {t(`status.${detail.status}`)}{active(detail.status) && ` ${detail.completed}/${detail.total}`}</p></div>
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
      {detail.mode === 'route' && detail.route_analysis && <RouteEvaluationPanel analysis={detail.route_analysis} />}
      <div className="audit-table-card">
          <div className="audit-table-scroll">
            {detail.mode === 'route'
              ? <table className="audit-table"><thead><tr><th>{t('detail.input')}</th><th>{t('detail.expectedRoute')}</th><th>{t('detail.predictedRoute')}</th><th>{t('detail.confidence')}</th><th>{t('detail.result')}</th><th>{t('detail.reason')}</th></tr></thead>
                <tbody>{detail.results.map((item) => (
                  <tr key={item.index}>
                    <td>{item.input}</td><td>{item.expected_route_name ?? item.expected_route ?? '—'}</td><td>{item.predicted_route_name ?? '—'}</td>
                    <td>{item.confidence == null ? '—' : item.confidence.toFixed(2)}</td>
                    <td>{t(`itemStatus.${item.status}`)}</td><td>{t(`routeReason.${item.reason}`, { defaultValue: item.reason })}</td>
                  </tr>
                ))}</tbody></table>
              : <table className="audit-table"><thead><tr><th>{t('detail.input')}</th><th>{t('detail.expected')}</th><th>{t('detail.actual')}</th><th>{t('detail.result')}</th><th>{t('detail.reason')}</th></tr></thead>
                <tbody>{detail.results.map((item) => (
                  <tr key={item.index}>
                    <td>{item.input}</td><td>{item.expected || '—'}</td><td>{item.output ?? '—'}</td>
                    <td>{t(`itemStatus.${item.status}`)}<small className="platform-tenant-slug">{detail.metrics.map((metric) => `${t(`metrics.${metric}`)} ${item.scores[metric] ? '✓' : '✗'}`).join(' · ')}</small></td>
                    <td>{item.reason}{item.run_id && <small className="platform-tenant-slug"><Link to="/traces">{t('detail.trace')}</Link></small>}</td>
                  </tr>
                ))}</tbody></table>}
          </div>
      </div>
    </section>
  )
}

function RouteEvaluationPanel({ analysis }: { analysis: RouteAnalysis }) {
  const { t } = useTranslation('evaluations')
  const names = new Map<string, string>()
  analysis.confusion_matrix.forEach((row) => {
    names.set(row.expected_route, row.expected_route_name)
    row.predictions.forEach((prediction) => names.set(prediction.route, prediction.route_name))
  })
  const routes = [...names.keys()]
  const counts = new Map<string, number>()
  analysis.confusion_matrix.forEach((row) => row.predictions.forEach((prediction) => {
    counts.set(`${row.expected_route}:${prediction.route}`, prediction.count)
  }))
  return (
    <section className="audit-table-card route-evaluation-analysis">
      <header className="detail-card-head">
          <h2>{t('route.analysis')}</h2>
          <span>{analysis.recommended_threshold == null ? t('route.noRecommendation', { target: analysis.target_accuracy }) : t('route.recommendation', { threshold: analysis.recommended_threshold.toFixed(2), target: analysis.target_accuracy })}</span>
      </header>
      <div className="audit-table-scroll">
        <table className="audit-table">
          <caption>{t('route.perRoute')}</caption>
          <thead><tr><th>{t('route.target')}</th><th>{t('route.precision')}</th><th>{t('route.recall')}</th><th>{t('route.support')}</th></tr></thead>
          <tbody>{analysis.per_route.map((row) => (
            <tr key={row.route}><th scope="row">{row.route_name}</th><td>{row.precision == null ? '—' : `${row.precision}%`}</td><td>{row.recall == null ? '—' : `${row.recall}%`}</td><td>{row.support}</td></tr>
          ))}</tbody>
        </table>
      </div>
      <div className="audit-table-scroll">
          <table className="audit-table">
            <caption>{t('route.confusion')}</caption>
            <thead><tr><th>{t('route.expected')}</th>{routes.map((route) => <th key={route}>{names.get(route)}</th>)}</tr></thead>
            <tbody>{analysis.confusion_matrix.map((row) => (
              <tr key={row.expected_route}><th scope="row">{row.expected_route_name}</th>{routes.map((route) => <td key={route}>{counts.get(`${row.expected_route}:${route}`) ?? 0}</td>)}</tr>
            ))}</tbody>
          </table>
      </div>
      <div className="audit-table-scroll">
          <table className="audit-table">
            <caption>{t('route.calibration')}</caption>
            <thead><tr><th>{t('route.threshold')}</th><th>{t('route.directShare')}</th><th>{t('route.directAccuracy')}</th><th>{t('route.falseDirect')}</th></tr></thead>
            <tbody>{analysis.calibration.map((row) => (
              <tr key={row.threshold}><td>{row.threshold.toFixed(2)}</td><td>{row.direct_share}%</td><td>{row.direct_accuracy == null ? '—' : `${row.direct_accuracy}%`}</td><td>{row.false_direct}</td></tr>
            ))}</tbody>
          </table>
      </div>
      <div className="audit-table-scroll">
          <table className="audit-table">
            <caption>{t('route.confidence')}</caption>
            <thead><tr><th>{t('route.range')}</th><th>{t('route.count')}</th></tr></thead>
            <tbody>{analysis.confidence_distribution.map((row) => <tr key={row.range}><td>{row.range}</td><td>{row.count}</td></tr>)}</tbody>
          </table>
      </div>
    </section>
  )
}
