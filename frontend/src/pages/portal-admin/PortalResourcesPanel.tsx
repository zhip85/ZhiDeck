import { SlidersHorizontal, History, Search, Bot, BookOpen, Layers, ChevronRight } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { ConfirmDialog } from '../../components/ConfirmDialog'

type Binding = { entry_id: string; version: string; app_id: string | null }
type Access = { enabled: boolean; audience: 'all' | 'orgs' | 'admins'; organization_ids: string[]; row_version: number }
type Option = { entry_id: string; name: string; kind: string; status: string; version: string; apps: { id: string; name: string }[]; access: Access }
type Policy = { enabled: boolean; allowed_kinds: string[]; max_tool_calls: number; timeout_seconds: number }
type Config = { bindings?: Binding[] } & Partial<Policy>
type State = { row_version: number; draft: Config; effective: Config; can_edit?: boolean; versions: { id: string; sequence: number }[]; options?: Option[]; organizations?: { id: string; name: string }[]; policy: Policy }
type Preview = { before: Config; after: Config; can_publish: boolean; errors: { code: string; message: string }[] }
const kinds = ['kb', 'agent', 'mcp_tool', 'api_tool', 'skill', 'dify_workflow', 'dify_chatflow']
const categories = [
  { key: 'all', kinds: [] as string[] },
  { key: 'knowledge', kinds: ['kb'] },
  { key: 'agents', kinds: ['agent'] },
  { key: 'tools', kinds: ['skill', 'api_tool', 'mcp_tool'] },
  { key: 'flows', kinds: ['dify_workflow', 'dify_chatflow'] },
]

export function PortalResourcesPanel({ tenantId, onSummary }: { tenantId?: string; onSummary?: (value: { available: number }) => void }) {
  const { t } = useTranslation('portal')
  const [state, setState] = useState<State | null>(null)
  const [draft, setDraft] = useState<Config>({})
  const [access, setAccess] = useState<Record<string, Access>>({})
  const [preview, setPreview] = useState<Preview | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [loadAttempt, setLoadAttempt] = useState(0)
  const [rollback, setRollback] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [categoryFilter, setCategoryFilter] = useState('all')
  const [selectedOnly, setSelectedOnly] = useState(false)
  const path = tenantId ? '/api/v1/portal/agent/resources' : '/api/v1/platform/portal-agent/resources'
  const accept = (value: State) => {
    setState(value); setDraft(value.draft); setPreview(null)
    setAccess(Object.fromEntries((value.options ?? []).map(option => [option.entry_id, option.access])))
  }
  useEffect(() => {
    let active = true
    setError('')
    apiRequest<State>(path, {}, tenantId).then(value => { if (active) accept(value) }).catch((e: Error) => { if (active) setError(e.message || t('loadFailed')) })
    return () => { active = false }
  }, [path, tenantId, loadAttempt, t])
  useEffect(() => { if (state) onSummary?.({ available: (state.options ?? []).filter(option => option.status === 'available').length }) }, [state, onSummary])
  const editable = state && state.can_edit !== false && !busy
  const dirty = state && JSON.stringify(draft) !== JSON.stringify(state.draft)
  const bindings = draft.bindings ?? []
  const selectedIds = new Set(bindings.map(binding => binding.entry_id))
  const activeCategory = categories.find(category => category.key === categoryFilter) ?? categories[0]
  const visibleOptions = (state?.options ?? []).filter(option =>
    (activeCategory.key === 'all' || activeCategory.kinds.includes(option.kind)) &&
    (!search.trim() || option.name.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase())) &&
    (!selectedOnly || selectedIds.has(option.entry_id)),
  )
  const change = (value: Config) => { setDraft(value); setPreview(null) }
  async function request(action: 'save' | 'preview' | 'publish', rollback?: string) {
    if (!state) return
    setBusy(true); setError('')
    try {
      const body = action === 'publish' ? { row_version: state.row_version, rollback_version_id: rollback ?? null } : { row_version: state.row_version, config: draft }
      const url = action === 'save' ? path : `${path}/${action}`
      const response = await apiRequest<State | Preview>(url, { method: action === 'save' ? 'PUT' : 'POST', body: JSON.stringify(body) }, tenantId)
      if (action === 'preview') setPreview(response as Preview)
      else accept(response as State)
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) } finally { setBusy(false) }
  }
  async function saveAccess(option: Option) {
    setBusy(true); setError('')
    try {
      const value = await apiRequest<Access>(`${path}/${option.entry_id}/access`, { method: 'PUT', body: JSON.stringify(access[option.entry_id]) }, tenantId)
      setAccess(current => ({ ...current, [option.entry_id]: value }))
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) } finally { setBusy(false) }
  }
  const toggle = (option: Option, selected: boolean) => change({ bindings: selected
    ? [...bindings, { entry_id: option.entry_id, version: option.version, app_id: option.apps[0]?.id ?? null }]
    : bindings.filter(binding => binding.entry_id !== option.entry_id) })
  if (!state) return error ? <p role="alert">{error} <button className="text-button" type="button" onClick={() => setLoadAttempt(value => value + 1)}>{t('assistants:retry')}</button></p> : <p role="status">{t('resources.loading')}</p>
  const label = (id: string) => state.options?.find(option => option.entry_id === id)?.name ?? t('resources.invalid')
  const bindingLabel = (binding: Binding) => {
    const app = state.options?.find(option => option.entry_id === binding.entry_id)?.apps.find(app => app.id === binding.app_id)
    return `${label(binding.entry_id)} · ${binding.version.slice(0, 12)}${binding.app_id ? ` · ${app?.name ?? t('resources.invalid')}` : ''}`
  }
  const policyPreview = (config: Config) => <dl>
    <dt>{t('resources.enabled')}</dt><dd><input type="checkbox" checked={config.enabled ?? true} disabled aria-label={t('resources.enabled')} /></dd>
    <dt>{t('resources.policyTitle')}</dt><dd>{(config.allowed_kinds ?? []).map(kind => t(`resources.kinds.${kind}`)).join(' · ') || '—'}</dd>
    <dt>{t('resources.maxCalls')}</dt><dd>{config.max_tool_calls}</dd>
    <dt>{t('resources.timeout')}</dt><dd>{config.timeout_seconds}</dd>
  </dl>
  return <div className="ai-editor-shell"><section className="detail-card portal-resource-panel">
    <header className="ai-settings-section-heading"><div className="ai-settings-title"><span className="ai-settings-icon"><SlidersHorizontal size={22} /></span><div><h2>{t(tenantId ? 'resources.title' : 'resources.policyTitle')}</h2><p>{t(tenantId ? 'resources.hint' : 'resources.policyHint')}</p></div></div>{tenantId && <span className="ai-resource-count">{t('resources.selectedCount', { count: bindings.length })}</span>}</header>
    {error && <p role="alert" className="form-error">{error}</p>}
    <fieldset className="ai-resource-form" disabled={!editable}>
      {!tenantId && <>
        <label className="ai-resource-enable"><input type="checkbox" checked={draft.enabled ?? true} onChange={e => change({ ...draft, enabled: e.target.checked })} />{t('resources.enabled')}</label>
        <div className="ai-resource-kind-grid">{kinds.map(kind => <label className="ai-resource-kind" key={kind}><input type="checkbox" checked={(draft.allowed_kinds ?? []).includes(kind)} onChange={e => change({ ...draft, allowed_kinds: e.target.checked ? [...(draft.allowed_kinds ?? []), kind] : (draft.allowed_kinds ?? []).filter(k => k !== kind) })} />{t(`resources.kinds.${kind}`)}</label>)}</div>
        <div className="ai-resource-limits"><label>{t('resources.maxCalls')}<input type="number" min={1} max={100} value={draft.max_tool_calls ?? 20} onChange={e => change({ ...draft, max_tool_calls: Number(e.target.value) })} /></label>
        <label>{t('resources.timeout')}<input type="number" min={5} max={300} value={draft.timeout_seconds ?? 60} onChange={e => change({ ...draft, timeout_seconds: Number(e.target.value) })} /></label></div>
      </>}
      {tenantId && <>
        <div className="portal-resource-categories" role="group" aria-label={t('resources.categoriesLabel')}>
          {categories.map(category => {
            const options = (state.options ?? []).filter(option => category.key === 'all' || category.kinds.includes(option.kind))
            const selected = options.filter(option => selectedIds.has(option.entry_id)).length
            const available = options.filter(option => option.status === 'available').length
            return <button type="button" key={category.key} aria-pressed={categoryFilter === category.key} onClick={() => setCategoryFilter(category.key)}><span>{t(`resources.categories.${category.key}`)}</span><small aria-label={t('resources.categoryCounts', { selected, available })}>{selected} / {available}</small></button>
          })}
        </div>
        <div className="portal-resource-toolbar portal-resource-filterbar"><label><Search size={16} /><input aria-label={t('resources.search')} placeholder={t('resources.search')} value={search} onChange={e => setSearch(e.target.value)} /></label><label className="portal-resource-selected-filter"><input type="checkbox" checked={selectedOnly} onChange={e => setSelectedOnly(e.target.checked)} />{t('resources.selectedOnly')}</label></div>
        <p className="portal-resource-filter-hint">{t('resources.categoryCountsHint')} · {t('resources.matchingCount', { count: visibleOptions.length })}</p>
        <div className="portal-resource-list">{visibleOptions.map(option => {
          const selected = bindings.find(binding => binding.entry_id === option.entry_id)
          const acl = access[option.entry_id]
          const Icon = option.kind === 'kb' ? BookOpen : option.kind === 'skill' ? Layers : Bot
          return <section key={option.entry_id} className={`portal-resource-row${option.status !== 'available' ? ' is-unavailable' : ''}`}>
            <label><input type="checkbox" checked={!!selected} disabled={option.status !== 'available' && !selected} onChange={e => toggle(option, e.target.checked)} /><span className="portal-resource-icon"><Icon size={18} /></span><span className="portal-resource-description"><strong>{option.name}</strong><small>{t(`resources.kinds.${option.kind}`)} · <em>{t(option.status === 'available' ? 'resources.available' : 'resources.invalid')}</em></small></span></label>
            {selected && <>
              {selected.version !== option.version && <p role="alert">{t('resources.changedVersion')} <button type="button" onClick={() => change({ bindings: bindings.map(b => b.entry_id === option.entry_id ? { ...b, version: option.version } : b) })}>{t('resources.useVersion')}</button></p>}
              {option.kind === 'agent' && <label>{t('resources.app')}<select value={selected.app_id ?? ''} onChange={e => change({ bindings: bindings.map(b => b.entry_id === option.entry_id ? { ...b, app_id: e.target.value || null } : b) })}><option value="">{t('resources.chooseApp')}</option>{option.apps.map(app => <option key={app.id} value={app.id}>{app.name}</option>)}</select></label>}
            </>}
            <details><summary>{t('resources.employeeAccess')} · {t(!acl.enabled ? 'resources.accessOff' : acl.audience === 'all' ? 'resources.all' : acl.audience === 'orgs' ? 'resources.orgs' : 'resources.admins')}<ChevronRight size={14} /></summary>
              <p>{t('resources.accessHint')}</p>
              <label><input type="checkbox" checked={acl.enabled} onChange={e => setAccess(current => ({ ...current, [option.entry_id]: { ...acl, enabled: e.target.checked } }))} />{t('resources.accessEnabled')}</label>
              <select aria-label={t('resources.scope')} value={acl.audience} onChange={e => setAccess(current => ({ ...current, [option.entry_id]: { ...acl, audience: e.target.value as Access['audience'], organization_ids: [] } }))}>
                <option value="all">{t('resources.all')}</option><option value="orgs">{t('resources.orgs')}</option><option value="admins">{t('resources.admins')}</option>
              </select>
              {acl.audience === 'orgs' && <select multiple aria-label={t('resources.orgs')} value={acl.organization_ids} onChange={e => setAccess(current => ({ ...current, [option.entry_id]: { ...acl, organization_ids: [...e.target.selectedOptions].map(o => o.value) } }))}>{(state.organizations ?? []).map(org => <option key={org.id} value={org.id}>{org.name}</option>)}</select>}
              <button type="button" onClick={() => void saveAccess(option)}>{t('resources.saveAccess')}</button>
            </details>
          </section>
        })}</div>
        {!!state.options?.length && !visibleOptions.length && <p className="portal-resource-empty">{t('resources.noMatches')} <button type="button" className="secondary-button" onClick={() => { setSearch(''); setCategoryFilter('all'); setSelectedOnly(false) }}>{t('resources.clearFilters')}</button></p>}
        {!state.options?.length && <p>{t('resources.empty')}</p>}
        {bindings.filter(b => !state.options?.some(o => o.entry_id === b.entry_id)).map(b => <p key={b.entry_id} role="alert">{t('resources.invalid')} <button type="button" onClick={() => change({ bindings: bindings.filter(v => v.entry_id !== b.entry_id) })}>{t('resources.remove')}</button></p>)}
      </>}

    </fieldset>
    {preview && <section className="ai-settings-preview"><h3>{t('resources.preview')}</h3>{preview.errors.map(e => <p role="alert" key={e.code}>{e.message}</p>)}
      <p>{t('resources.rollbackHint')}</p>
      {tenantId ? <><h4>{t('resources.before')}</h4><ul>{(preview.before.bindings ?? []).map(b => <li key={b.entry_id}>{bindingLabel(b)}</li>)}</ul><h4>{t('resources.after')}</h4><ul>{(preview.after.bindings ?? []).map(b => <li key={b.entry_id}>{bindingLabel(b)}</li>)}</ul></> : <><h4>{t('resources.before')}</h4>{policyPreview(preview.before)}<h4>{t('resources.after')}</h4>{policyPreview(preview.after)}</>}
    </section>}
    <details className="ai-settings-history"><summary><History size={17} />{t('resources.history')}<span>{state.versions.length}</span></summary><div className="ai-settings-history-list"><p>{t('resources.rollbackHint')}</p>
    {state.versions.map(v => <div className="ai-settings-history-row" key={v.id}><strong>v{v.sequence}</strong> <button className="secondary-button" type="button" disabled={!editable || !!dirty} onClick={() => setRollback(v.id)}>{t('resources.rollback')}</button></div>)}</div></details>
    {rollback && <ConfirmDialog title={t('resources.rollback')} body={t('resources.confirmRollback')} onCancel={() => setRollback(null)} onConfirm={async () => { await request('publish', rollback); setRollback(null) }} />}
  </section><fieldset className="ai-publish-bar" disabled={!editable}><div className={`ai-publish-state${dirty ? ' is-dirty' : ''}`}><i /><div><strong>{t(tenantId ? 'resources.title' : 'resources.policyTitle')}<span>{t('settings.draftToPublish')}</span></strong><small>{t(dirty ? 'settings.unsaved' : 'settings.upToDate')}</small></div></div>      <div className="ai-publish-actions"><button className="secondary-button" type="button" onClick={() => void request('preview')}>{t('resources.preview')}</button>
      <button className="secondary-button" type="button" disabled={!dirty} onClick={() => void request('save')}>{t('resources.save')}</button>
      <button className="primary-button" type="button" disabled={!!dirty || !state.row_version || preview?.can_publish === false} onClick={() => void request('publish')}>{t('resources.publish')}</button></div></fieldset></div>
}
