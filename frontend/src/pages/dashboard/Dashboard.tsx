import { useEffect, useState } from 'react'
import { Activity, ArrowRight, BookOpen, Bot, Check, Plus, Radio, Sparkles, Users } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { CreateModal } from '../../components/CreateModal'
import { formatRelativeTime } from '../../i18n/format'
import type { CurrentUser, TenantMembership } from '../../types'

type Summary = { total: number; published: number; draft: number; disabled: number; monthly_conversations: number | null }
type Usage = {
  points_used: number
  points_quota: number | null
  budget: { monthly_points: number; percent_used: number }
  history: { month: string; points: number }[]
  by_assistant: { assistant_id: string | null; name: string; points: number; share: number; other: boolean }[]
}
type Approvals = { pending_mine: number; completed_this_month: number }
type AuditEntry = { id: string; created_at: string; actor_name: string; description: string; category: string; result: 'success' | 'warning' | 'failure' }

/** What a signed-in person sees first: the numbers of this workspace (never sample data), what needs doing, and what happened last. */
export function Dashboard({ user, tenant }: { user: CurrentUser; tenant: TenantMembership | null }) {
  const { t, i18n } = useTranslation('dashboard')
  const tenantId = tenant?.id ?? ''
  const [createOpen, setCreateOpen] = useState(false)
  const [summary, setSummary] = useState<Summary | null>(null)
  const [usage, setUsage] = useState<Usage | null>(null)
  const [approvals, setApprovals] = useState<Approvals | null>(null)
  const [events, setEvents] = useState<AuditEntry[] | null>(null)

  // Each block loads on its own and simply stays out when the role may not see it: one denied request must not blank the page.
  useEffect(() => {
    if (!tenantId) return
    let active = true
    const load = <T,>(path: string, set: (value: T | null) => void) => {
      apiRequest<T>(path, {}, tenantId, true).then((value) => { if (active) set(value) }).catch(() => { if (active) set(null) })
    }
    load<Summary>('/api/v1/assistants/summary', setSummary)
    load<Usage>('/api/v1/tenant/usage', setUsage)
    load<Approvals>('/api/v1/approvals/summary', setApprovals)
    // Sign-ins fill the log and say nothing: the recent activity is what was changed.
    load<{ events: AuditEntry[] }>('/api/v1/audit/events?limit=40', (value) => setEvents(value ? value.events.filter((event) => event.category !== 'security').slice(0, 5) : null))
    return () => { active = false }
  }, [tenantId])

  const now = new Date()
  const hour = now.getHours()
  const part = hour < 12 ? 'morning' : hour < 18 ? 'afternoon' : 'evening'
  const date = now.toLocaleDateString(i18n.language, { weekday: 'long', month: 'long', day: 'numeric' })
  const number = (value: number | null | undefined) => (value === null || value === undefined ? '—' : value.toLocaleString(i18n.language))
  const points = (value: number) => (value >= 1_000_000 ? `${(value / 1_000_000).toFixed(2)}M` : value >= 10_000 ? `${(value / 1_000).toFixed(1)}K` : value.toLocaleString(i18n.language))
  const top = (usage?.by_assistant ?? []).filter((row) => !row.other).slice(0, 3)

  const attention: { key: string; text: string; to: string }[] = []
  if (summary && summary.total === 0) attention.push({ key: 'none', text: t('attention.noAgents'), to: '/assistants' })
  else if (summary && summary.published === 0) attention.push({ key: 'unpublished', text: t('attention.noPublished'), to: '/assistants' })
  else if (summary && summary.draft > 0) attention.push({ key: 'drafts', text: t('attention.drafts', { count: summary.draft }), to: '/assistants' })
  if (approvals && approvals.pending_mine > 0) attention.push({ key: 'approvals', text: t('attention.approvals', { count: approvals.pending_mine }), to: '/approvals' })
  if (usage && usage.budget.percent_used >= 80) attention.push({ key: 'budget', text: t('attention.budget', { percent: Math.round(usage.budget.percent_used) }), to: '/settings/usage' })

  return (
    <>
      <section className="welcome-row">
        <div>
          <div className="eyebrow"><span className="eyebrow-dot" />{date}</div>
          <h1>{t(`greeting.${part}`)}，{user.display_name}<span className="greeting-comma">。</span></h1>
          <p>{t('subtitle', { tenant: tenant?.name ?? '' })}</p>
        </div>
        <button className="primary-button" type="button" onClick={() => setCreateOpen(true)}>
          <Plus size={17} /> {t('create')}
        </button>
      </section>

      <section className="metric-grid" aria-label={t('metrics.label')}>
        <MetricCard label={t('metrics.conversations')} value={number(summary?.monthly_conversations)} detail={t('metrics.conversationsNote')} icon={<Activity size={17} />} />
        <MetricCard label={t('metrics.published')} value={number(summary?.published)} detail={summary ? t('metrics.publishedNote', { total: summary.total, draft: summary.draft }) : ''} icon={<Bot size={17} />} />
        <MetricCard
          label={t('metrics.points')}
          value={usage ? points(usage.points_used) : '—'}
          detail={usage ? (usage.points_quota ? t('metrics.pointsNote', { quota: points(usage.points_quota) }) : t('metrics.pointsUnlimited')) : ''}
          icon={<Sparkles size={17} />}
          data={usage && usage.history.some((row) => row.points > 0) ? usage.history.map((row) => row.points) : undefined}
        />
        <MetricCard label={t('metrics.approvals')} value={number(approvals?.pending_mine)} detail={approvals ? t('metrics.approvalsNote', { count: approvals.completed_this_month }) : ''} icon={<Check size={17} />} />
      </section>

      <section className="content-grid">
        <div className="panel assistant-panel">
          <div className="panel-heading">
            <div>
              <div className="section-kicker">{t('top.kicker')}</div>
              <h2>{t('top.title')}</h2>
            </div>
            <Link className="quiet-link" to="/assistants">{t('top.all')} <ArrowRight size={15} /></Link>
          </div>
          {top.length === 0 ? (
            <p className="dashboard-empty">{t('top.empty')}</p>
          ) : (
            <div className="assistant-list">
              {top.map((row, index) => (
                <Link className="assistant-row" key={row.assistant_id ?? row.name} to={row.assistant_id ? `/assistants/${row.assistant_id}` : '/assistants'} aria-label={t('top.open', { name: row.name })}>
                  <span className={`assistant-avatar ${['lilac', 'amber', 'mint'][index % 3]}`}>{row.name.slice(0, 1)}</span>
                  <span className="assistant-name"><strong>{row.name}</strong></span>
                  <span className="assistant-usage"><strong>{points(row.points)}</strong><small>{t('top.points')}</small></span>
                  <span className="assistant-rate"><strong>{Math.round(row.share * 100)}%</strong><small>{t('top.share')}</small></span>
                  <span className="row-arrow"><ArrowRight size={15} /></span>
                </Link>
              ))}
            </div>
          )}
        </div>

        <div className="panel run-panel">
          <div className="panel-heading">
            <div>
              <div className="section-kicker">{t('attention.kicker')}</div>
              <h2>{t('attention.title')}</h2>
            </div>
          </div>
          {attention.length === 0 ? (
            <p className="dashboard-empty">{t('attention.clear')}</p>
          ) : (
            <ul className="attention-list">
              {attention.map((item) => (
                <li key={item.key}><Link to={item.to}><span>{item.text}</span><ArrowRight size={15} /></Link></li>
              ))}
            </ul>
          )}
        </div>
      </section>

      <section className="bottom-grid">
        <div className="panel activity-panel">
          <div className="panel-heading">
            <div><div className="section-kicker">{t('activity.kicker')}</div><h2>{t('activity.title')}</h2></div>
            {events !== null && <Link className="quiet-link" to="/audit">{t('activity.all')} <ArrowRight size={14} /></Link>}
          </div>
          {events === null ? null : events.length === 0 ? (
            <p className="dashboard-empty">{t('activity.empty')}</p>
          ) : (
            <div className="activity-list">
              {events.map((event) => (
                <div className="activity-row" key={event.id}>
                  <span className={`activity-icon ${event.result === 'success' ? 'green' : event.result === 'warning' ? 'gold' : 'blue'}`}><Check size={14} /></span>
                  <span className="activity-copy"><strong>{event.description}</strong><small>{event.actor_name}</small></span>
                  <time>{formatRelativeTime(event.created_at)}</time>
                </div>
              ))}
            </div>
          )}
        </div>
        <div className="panel quick-panel">
          <div className="section-kicker">{t('next.kicker')}</div>
          <h2>{t('next.title')}</h2>
          <p>{t('next.hint')}</p>
          <div className="quick-actions">
            <Link to="/knowledge"><span className="quick-icon gold"><BookOpen size={16} /></span><span><strong>{t('next.knowledge')}</strong><small>{t('next.knowledgeHint')}</small></span><ArrowRight size={15} /></Link>
            <Link to="/channels"><span className="quick-icon violet"><Radio size={16} /></span><span><strong>{t('next.channels')}</strong><small>{t('next.channelsHint')}</small></span><ArrowRight size={15} /></Link>
            <Link to="/members"><span className="quick-icon gold"><Users size={16} /></span><span><strong>{t('next.members')}</strong><small>{t('next.membersHint')}</small></span><ArrowRight size={15} /></Link>
          </div>
        </div>
      </section>
      <footer className="page-footer"><span>{t('footer')}</span></footer>
      {createOpen && <CreateModal title={t('create')} onClose={() => setCreateOpen(false)} />}
    </>
  )
}

export function MetricCard({ label, value, detail, icon, data }: { label: string; value: string; detail?: string; icon: React.ReactNode; data?: number[] }) {
  const peak = data ? Math.max(...data, 1) : 1
  return (
    <article className="metric-card">
      <div className="metric-top"><span>{label}</span><span className="metric-icon">{icon}</span></div>
      <div className="metric-value-row"><strong>{value}</strong></div>
      <div className="metric-bottom">
        <span>{detail}</span>
        {data && <div className="mini-chart" aria-hidden="true">{data.map((point, index) => <i key={index} style={{ height: `${Math.max(8, (point / peak) * 100)}%` }} />)}</div>}
      </div>
    </article>
  )
}
