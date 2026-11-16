import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import type { TenantMembership } from '../../types'
import { RoutingDialog } from './RoutingDialog'
import type { RegistryEntry, RegistryList } from './types'

/**
 * “意图与路由” block for the page of one capability (T-175). A capability's intent description, examples, direct call, timeout
 * and retry belong to the capability itself, so they are set where the capability is managed: an MCP server's tools, an API
 * plugin's operations, a Skill, a Dify flow, a sub-agent, a knowledge base. ``sourceId`` is the id of that page's owner; the
 * entries are the ones the registry derived from it. Which agent can see an entry is decided by mounting, not here.
 */
export function RoutingPolicy({ sourceId, tenant, refreshKey }: { sourceId: string; tenant: TenantMembership; refreshKey?: unknown }) {
  const { t } = useTranslation('capabilities')
  const canEdit = tenant.access_mode === 'full' && tenant.permissions.includes('capabilities:edit')
  const [items, setItems] = useState<RegistryEntry[] | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [editing, setEditing] = useState<RegistryEntry | null>(null)

  const load = useCallback(() => {
    apiRequest<RegistryList>(`/api/v1/registry/entries?source_id=${encodeURIComponent(sourceId)}`, {}, tenant.id)
      .then((data) => { setItems(data.items); setError('') })
      .catch((requestError: Error) => setError(requestError.message || t('registry.loadFailed')))
  }, [sourceId, tenant.id, t])

  const visible = tenant.permissions.includes('capabilities:view')
  useEffect(() => { if (visible) load() }, [load, refreshKey, visible])

  if (!visible) return null
  return (
    <section className="routing-policy">
      <h3>{t('routing.title')}</h3>
      <p className="wizard-muted">{t('routing.hint')}</p>
      {notice && <p className="assistants-notice" role="status">{notice}</p>}
      {error && <p className="form-error" role="alert">{error}</p>}
      {items && items.length === 0 && !error && <p className="wizard-muted">{t('routing.empty')}</p>}
      {items && items.length > 0 && (
        <ul className="routing-list">
          {items.map((entry) => (
            <li key={entry.id}>
              <div className="routing-main">
                <strong>{entry.name}</strong>
                {entry.status !== 'available' && <span className="flows-tag">{t(`registry.status.${entry.status}`)}</span>}
                {entry.unstable && <span className="flows-tag" title={t('registry.unstableHint')}>{t('registry.unstable')}</span>}
                <span className="flows-tag">{entry.direct_enabled ? t('registry.direct') : t('registry.notDirect')}</span>
                <p>{entry.intent_description || t('routing.noIntent')}</p>
              </div>
              <button className="text-button" onClick={() => setEditing(entry)} type="button">{canEdit ? t('routing.edit') : t('routing.view')}</button>
            </li>
          ))}
        </ul>
      )}
      {editing && <RoutingDialog canEdit={canEdit} entry={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); setNotice(t('registry.dialog.saved')); load() }} tenantId={tenant.id} />}
    </section>
  )
}
