import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { formatRelativeTime } from '../../i18n/format'

type Annotation = {
  id: string
  conversation_id: string
  message_id: string
  assistant_id: string
  assistant_name: string
  label: 'correct' | 'incorrect_answer' | 'unsafe' | 'missing_knowledge'
  note: string | null
  status: 'pending' | 'resolved'
  annotated_by_name: string | null
  resolved_at: string | null
  row_version: number
  created_at: string
  updated_at: string
}
type Page = { items: Annotation[]; total: number; limit: number; offset: number }
type AssistantOption = { id: string; name: string }

export function AnnotationsPage({ tenantId, canEdit, canDelete }: { tenantId: string; canEdit: boolean; canDelete: boolean }) {
  const { t } = useTranslation('annotations')
  const [rows, setRows] = useState<Page | null>(null)
  const [status, setStatus] = useState('')
  const [label, setLabel] = useState('')
  const [assistantId, setAssistantId] = useState('')
  const [assistants, setAssistants] = useState<AssistantOption[]>([])
  const [q, setQ] = useState('')
  const [error, setError] = useState('')
  const [offset, setOffset] = useState(0)
  const pageSize = 30

  const load = useCallback(() => {
    const params = new URLSearchParams({ limit: String(pageSize), offset: String(offset) })
    if (status) params.set('status', status)
    if (label) params.set('label', label)
    if (assistantId) params.set('assistant_ids', assistantId)
    if (q.trim()) params.set('q', q.trim())
    apiRequest<Page>(`/api/v1/annotations?${params}`, {}, tenantId).then(setRows).catch((failure: Error) => setError(failure.message))
  }, [tenantId, status, label, assistantId, q, offset])
  useEffect(load, [load])
  useEffect(() => {
    apiRequest<{ items: AssistantOption[] }>('/api/v1/assistants?limit=100&sort=name_asc', {}, tenantId)
      .then((value) => setAssistants(value.items))
      .catch(() => setAssistants([]))
  }, [tenantId])

  async function resolve(row: Annotation) {
    try {
      await apiRequest(`/api/v1/annotations/${row.id}/resolve`, { method: 'POST' }, tenantId)
      load()
    } catch (failure) { setError(failure instanceof Error ? failure.message : t('failed')) }
  }
  async function remove(row: Annotation) {
    try {
      await apiRequest(`/api/v1/annotations/${row.id}`, { method: 'DELETE' }, tenantId)
      load()
    } catch (failure) { setError(failure instanceof Error ? failure.message : t('failed')) }
  }

  return (
    <section className="audit-page">
      <div className="welcome-row audit-heading">
        <div><div className="eyebrow"><span className="eyebrow-dot" />{t('eyebrow')}</div><h1>{t('title')}</h1><p>{t('subtitle')}</p></div>
        <Link className="primary-button" to="/conversations">{t('new')}</Link>
      </div>
      {rows && <div className="audit-pagination"><span>{t('pagination', { page: Math.floor(offset / pageSize) + 1, pages: Math.max(1, Math.ceil(rows.total / pageSize)) })}</span><div>
        <button className="secondary-button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - pageSize))} type="button">{t('prev')}</button>
        <button className="secondary-button" disabled={offset + pageSize >= rows.total} onClick={() => setOffset(offset + pageSize)} type="button">{t('next')}</button>
      </div></div>}
      <div className="live-toolbar">
        <input aria-label={t('search')} onChange={(event) => { setQ(event.target.value); setOffset(0) }} placeholder={t('search')} value={q} />
        <select aria-label={t('status')} onChange={(event) => { setStatus(event.target.value); setOffset(0) }} value={status}>
          <option value="">{t('allStatus')}</option><option value="pending">{t('pending')}</option><option value="resolved">{t('resolved')}</option>
        </select>
        <select aria-label={t('label')} onChange={(event) => { setLabel(event.target.value); setOffset(0) }} value={label}>
          <option value="">{t('allLabels')}</option><option value="correct">{t('labels.correct')}</option><option value="incorrect_answer">{t('labels.incorrect_answer')}</option><option value="unsafe">{t('labels.unsafe')}</option><option value="missing_knowledge">{t('labels.missing_knowledge')}</option>
        </select>
        <select aria-label={t('assistant')} onChange={(event) => { setAssistantId(event.target.value); setOffset(0) }} value={assistantId}>
          <option value="">{t('allAssistants')}</option>
          {assistants.map((assistant) => <option key={assistant.id} value={assistant.id}>{assistant.name}</option>)}
        </select>
      </div>
      {error && <div className="members-error" role="alert">{error}</div>}
      <div className="audit-table-card">
        {rows?.items.length === 0 ? <div className="audit-empty">{t('empty')}</div> : (
          <div className="audit-table-scroll"><table className="audit-table"><thead><tr><th>{t('columns.assistant')}</th><th>{t('columns.label')}</th><th>{t('columns.note')}</th><th>{t('columns.status')}</th><th>{t('columns.created')}</th><th /></tr></thead>
            <tbody>{rows?.items.map((row) => (
              <tr key={row.id}>
                <td><strong>{row.assistant_name}</strong><small className="platform-tenant-slug"><Link to={`/conversations/${row.conversation_id}`}>{row.conversation_id.slice(0, 8)}</Link></small></td>
                <td>{t(`labels.${row.label}`)}</td><td>{row.note || '—'}</td><td>{t(row.status)}</td><td>{formatRelativeTime(row.created_at)}</td>
                <td>{canEdit && row.status === 'pending' && <button className="secondary-button" onClick={() => resolve(row)} type="button">{t('resolve')}</button>}{canDelete && <button className="text-button" onClick={() => remove(row)} type="button">{t('delete')}</button>}</td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </div>
    </section>
  )
}
