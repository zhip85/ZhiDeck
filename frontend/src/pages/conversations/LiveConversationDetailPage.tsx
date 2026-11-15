import { useCallback, useEffect, useState } from 'react'
import { ArrowLeft, ThumbsDown, ThumbsUp } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link, useParams } from 'react-router-dom'
import { apiRequest } from '../../api'
import { ConfirmDialog } from '../../components/ConfirmDialog'
import { formatRelativeTime } from '../../i18n/format'
import { qualityBand } from './quality'
import type { Status } from './quality'

type Message = { id: string; seq: number; role: string; content: string; feedback: 'up' | 'down' | null; run_id: string | null; trace_id: string | null; citations: { document?: string; document_name?: string; snippet?: string }[] | null; created_at: string }
type Detail = {
  id: string; assistant_id: string; assistant_name: string; status: Status; channel: string
  user: { id: string | null; name: string | null; channel_type: string | null; identity: string | null; country: string | null; vip: boolean }
  meta: { assistant_version: string | null; environment: string; started_at: string; ended_at: string | null; turns: number; tokens: number; csat: number | null; quality_score: number | null; quality_detail: { understanding: number; grounded: number; resolved: number } | null; intent: string | null }
  messages: Message[]; can_intervene: boolean; can_export: boolean; can_delete_memory: boolean
}
type Memory = { id: string; file: string; type: string | null; content: string; created_at: string }

/** One conversation in full (OPS-004): the dialogue with each reply's call chain one click away, who the visitor is, and what is remembered of them. */
export function LiveConversationDetailPage({ tenantId }: { tenantId: string }) {
  const { t } = useTranslation('live')
  const { id } = useParams()
  const [detail, setDetail] = useState<Detail | null>(null)
  const [memory, setMemory] = useState<Memory[]>([])
  const [error, setError] = useState('')
  const [removing, setRemoving] = useState<Memory | null>(null)

  const load = useCallback(() => {
    apiRequest<Detail>(`/api/v1/live-conversations/${id}`, {}, tenantId).then((value) => { setDetail(value); setError('') }).catch((failure: Error) => setError(failure.message))
    apiRequest<{ items: Memory[] }>(`/api/v1/live-conversations/${id}/memory`, {}, tenantId).then((value) => setMemory(value.items)).catch(() => setMemory([]))
  }, [id, tenantId])
  useEffect(load, [load])

  async function removeMemory(entry: Memory) {
    try {
      await apiRequest(`/api/v1/live-conversations/${id}/memory/${entry.id}`, { method: 'DELETE' }, tenantId)
      setMemory((items) => items.filter((item) => item.id !== entry.id))
    } catch (failure) { setError(failure instanceof Error ? failure.message : t('failed')) }
    setRemoving(null)
  }

  if (error && !detail) return <section className="audit-page"><Link className="text-button" to="/conversations"><ArrowLeft size={14} /> {t('back')}</Link><div className="members-error" role="alert">{error}</div></section>
  if (!detail) return <section className="audit-page"><div className="audit-empty">{t('loading')}</div></section>
  const { meta, user } = detail
  return (
    <section className="audit-page live-detail">
      <Link className="text-button" to="/conversations"><ArrowLeft size={14} /> {t('back')}</Link>
      <div className="welcome-row audit-heading"><div><h1>{user.name ?? detail.id.slice(0, 8)}</h1><p>{detail.assistant_name} · {detail.channel} · <span className={`live-pill live-${detail.status}`}>{t(`statuses.${detail.status}`)}</span></p></div></div>
      {error && <div className="members-error" role="alert">{error}</div>}
      <div className="live-detail-grid">
        <div className="live-dialogue">
          {detail.messages.map((message) => (
            <article className={`live-message ${message.role}`} key={message.id}>
              <header><strong>{t(`roles.${message.role}`, message.role)}</strong><small>{formatRelativeTime(message.created_at)}</small>{message.feedback === 'up' && <ThumbsUp aria-label={t('feedback.up')} size={13} />}{message.feedback === 'down' && <ThumbsDown aria-label={t('feedback.down')} size={13} />}</header>
              <p>{message.content}</p>
              {message.citations && message.citations.length > 0 && <small className="wizard-muted">{t('sources')}：{message.citations.map((c) => c.document ?? c.document_name).filter(Boolean).join('、')}</small>}
              {message.role === 'assistant' && message.run_id && <Link className="text-button" to={`/traces?q=${message.run_id}`}>{t('chain')}</Link>}
            </article>
          ))}
        </div>
        <aside className="live-side">
          <section className="detail-card"><h2>{t('user.title')}</h2>
            <dl className="live-dl"><dt>{t('user.name')}</dt><dd>{user.name ?? '—'}{user.vip && ` · VIP`}</dd><dt>{t('user.identity')}</dt><dd>{user.identity ?? '—'}</dd><dt>{t('user.channel')}</dt><dd>{user.channel_type ?? detail.channel}{user.country ? ` · ${user.country}` : ''}</dd></dl>
          </section>
          <section className="detail-card"><h2>{t('meta.title')}</h2>
            <dl className="live-dl">
              <dt>{t('meta.version')}</dt><dd>{meta.assistant_version ?? '—'}</dd><dt>{t('meta.environment')}</dt><dd>{meta.environment}</dd>
              <dt>{t('meta.started')}</dt><dd>{new Date(meta.started_at).toLocaleString()}</dd><dt>{t('meta.ended')}</dt><dd>{meta.ended_at ? new Date(meta.ended_at).toLocaleString() : '—'}</dd>
              <dt>{t('meta.turns')}</dt><dd>{meta.turns}</dd><dt>Token</dt><dd>{meta.tokens}</dd>
              <dt>CSAT</dt><dd>{meta.csat === null ? '—' : `${Math.round(meta.csat * 100)}%`}</dd>
              <dt>{t('meta.quality')}</dt><dd>{meta.quality_score === null ? '—' : <span className={`quality quality-${qualityBand(meta.quality_score)}`}>{meta.quality_score}</span>}</dd>
              {meta.quality_detail && <><dt>{t('meta.understanding')}</dt><dd>{meta.quality_detail.understanding}</dd><dt>{t('meta.grounded')}</dt><dd>{meta.quality_detail.grounded}</dd><dt>{t('meta.resolved')}</dt><dd>{meta.quality_detail.resolved}</dd></>}
            </dl>
          </section>
          <section className="detail-card"><h2>{t('memory.title')}</h2>
            {memory.length === 0 && <p className="wizard-muted">{t('memory.empty')}</p>}
            <ul className="live-memory">{memory.map((entry) => <li key={entry.id}><span><small>{entry.file}{entry.type ? ` · ${entry.type}` : ''}</small>{entry.content}</span>{detail.can_delete_memory && <button className="text-button" onClick={() => setRemoving(entry)} type="button">{t('memory.delete')}</button>}</li>)}</ul>
          </section>
          <section className="detail-card"><h2>{t('actions.title')}</h2>
            <p className="wizard-muted">{t('actions.pending')}</p>
          </section>
        </aside>
      </div>
      {removing && <ConfirmDialog body={t('memory.deleteBody')} danger onCancel={() => setRemoving(null)} onConfirm={() => removeMemory(removing)} title={t('memory.delete')} />}
    </section>
  )
}
