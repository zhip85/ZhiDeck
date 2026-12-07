import { useEffect, useState } from 'react'
import { Search } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import PortalConversationItem from './PortalConversationItem'
import { usePortal } from './portalContext'
import type { PortalConversation } from './portalTypes'

/** Search the employee's own conversations by title. */
export function PortalSearch() {
  const { t } = useTranslation('portalApp')
  const { request, conversations } = usePortal()
  const [q, setQ] = useState('')
  const [items, setItems] = useState<PortalConversation[]>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      request<{ items: PortalConversation[] }>(`/api/v1/portal/me/conversations?${new URLSearchParams(q.trim() ? { q: q.trim() } : {})}`, { signal: controller.signal })
        .then((result) => { if (!controller.signal.aborted) { setItems(result.items); setError(''); setLoading(false) } })
        .catch((failure: Error) => { if (!controller.signal.aborted) { setError(failure.message); setLoading(false) } })
    }, 200)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [q, request, conversations, attempt])

  return (
    <section aria-label={t('search')} className="portal-sidebar-search" id="portal-sidebar-search">
      <label className="portal-search">
        <Search size={15} aria-hidden="true" />
        <input aria-label={t('searchPlaceholder')} autoFocus onChange={(event) => { setQ(event.target.value); setLoading(true) }} placeholder={t('searchPlaceholder')} value={q} />
      </label>
      {loading ? <p className="portal-hint" role="status">{t('loading')}</p> : error ? (
        <>
          <p className="portal-error" role="alert">{error}</p>
          <button className="text-button" onClick={() => { setLoading(true); setAttempt((value) => value + 1) }} type="button">{t('retry')}</button>
        </>
      ) : items.length === 0 ? <p className="portal-hint">{q.trim() ? t('searchNone') : t('noneYet')}</p> : (
        <div className="portal-conv-list">{items.map((c) => <PortalConversationItem conversation={c} key={c.id} />)}</div>
      )}
    </section>
  )
}
