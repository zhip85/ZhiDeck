import { Settings2, LayoutDashboard, MessageSquareText, UserRound, Palette, Archive, Save, Sparkles, ShieldCheck } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { BuiltinAgentPanel } from './BuiltinAgentPanel'
import { PortalResourcesPanel } from './PortalResourcesPanel'
import { apiRequest } from '../../api'
import type { TenantMembership } from '../../types'

type Settings = {
  portal_name: string
  default_audience: 'all' | 'orgs' | 'admins'
  nav_search: boolean
  nav_projects: boolean
  nav_app_library: boolean
  nav_recent: boolean
  nav_pinned: boolean
  file_upload: boolean
  voice_input: boolean
  profile_edit: boolean
  personal_memory: boolean
  task_notifications: boolean
  delisted_history: 'readonly' | 'hidden'
}
type Loaded = Settings & { row_version: number; can_edit: boolean }

const GROUPS = [
  { key: 'nav', icon: LayoutDashboard, switches: ['nav_search', 'nav_projects', 'nav_app_library', 'nav_recent', 'nav_pinned'] as (keyof Settings)[] },
  { key: 'session', icon: MessageSquareText, switches: ['file_upload', 'voice_input'] as (keyof Settings)[] },
  { key: 'personal', icon: UserRound, switches: ['profile_edit', 'personal_memory', 'task_notifications'] as (keyof Settings)[] },
]

/** Portal settings (演进 PRD 10.4): brand and defaults, navigation, conversation abilities, what employees may change.
 * The server enforces every switch; the employee side only reads them to hide menus. */
export function SettingsPanel({ tenant }: { tenant: TenantMembership }) {
  const { t } = useTranslation('portal')
  const [loaded, setLoaded] = useState<Loaded | null>(null)
  const [form, setForm] = useState<Settings | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [saving, setSaving] = useState(false)
  const [loadAttempt, setLoadAttempt] = useState(0)
  const [section, setSection] = useState<'ai' | 'resources' | 'experience'>('ai')
  const [aiSummary, setAiSummary] = useState<{ published: boolean; publishedAt: string | null } | null>(null)
  const [resourceSummary, setResourceSummary] = useState<{ available: number } | null>(null)
  const acceptAiSummary = useCallback((value: { published: boolean; publishedAt: string | null }) => setAiSummary(value), [])
  const acceptResourceSummary = useCallback((value: { available: number }) => setResourceSummary(value), [])

  useEffect(() => {
    setError('')
    apiRequest<Loaded>('/api/v1/portal/settings', {}, tenant.id)
      .then((data) => { setLoaded(data); setForm(data) })
      .catch((requestError: Error) => setError(requestError.message || t('loadFailed')))
  }, [tenant.id, t, loadAttempt])

  const canEdit = tenant.access_mode === 'full' && loaded?.can_edit === true
  const dirty = Boolean(loaded && form && (Object.keys(form) as (keyof Settings)[]).some((key) => form[key] !== loaded[key]))

  useEffect(() => {
    if (!dirty) return
    const guard = (event: BeforeUnloadEvent) => { event.preventDefault() }
    window.addEventListener('beforeunload', guard)
    return () => window.removeEventListener('beforeunload', guard)
  }, [dirty])

  function change<K extends keyof Settings>(key: K, value: Settings[K]) {
    setForm((current) => (current ? { ...current, [key]: value } : current))
    setNotice('')
  }

  async function save() {
    if (!form || !loaded) return
    setSaving(true)
    setError('')
    try {
      const saved = await apiRequest<Loaded>('/api/v1/portal/settings', { method: 'PUT', body: JSON.stringify({ ...Object.fromEntries(Object.entries(form).filter(([key]) => !['default_assistant_id', 'input_placeholder', 'answer_style'].includes(key))), row_version: loaded.row_version }) }, tenant.id)
      setLoaded(saved)
      setForm(saved)
      setNotice(t('settings.saved'))
    } catch (requestError) {
      // Nothing was saved: say so, never show a success (演进 PRD 16.2).
      setError(requestError instanceof Error ? requestError.message : t('actionFailed'))
    }
    setSaving(false)
  }

  if (!form) return error ? <p className="form-error" role="alert">{error} <button className="text-button" type="button" onClick={() => setLoadAttempt(value => value + 1)}>{t('assistants:retry')}</button></p> : <p role="status">{t('loading')}</p>

  return (
    <div className="portal-settings portal-settings-workspace">
      <div className="portal-settings-overview"><div className="portal-settings-overview-identity"><span className="ai-settings-icon"><Settings2 size={22} /></span><div><strong>{loaded?.portal_name || t('settings.brand.namePlaceholder', { tenant: tenant.name })}</strong><span><i className={aiSummary?.published ? 'is-published' : ''} />{t('settings.aiStatus')} · {aiSummary ? t(aiSummary.published ? 'settings.published' : 'settings.initialConfig') : t('loading')}{aiSummary?.publishedAt && ` · ${new Date(aiSummary.publishedAt).toLocaleString()}`}</span></div></div><dl><div><dt>{t('settings.overviewAudience')}</dt><dd>{t(`audience.${loaded?.default_audience ?? 'all'}`)}</dd></div><div><dt>{t('settings.availableResources')}</dt><dd>{resourceSummary ? t('settings.resourceCount', { count: resourceSummary.available }) : '—'}</dd></div></dl></div>
      <div className="portal-settings-sections" role="tablist" aria-label={t('settings.sectionsLabel')}>
        {(['ai', 'resources', 'experience'] as const).map((key, index) => {
          const Icon = key === 'ai' ? Sparkles : key === 'resources' ? ShieldCheck : LayoutDashboard
          return <button type="button" role="tab" id={`portal-tab-${key}`} aria-controls={`portal-panel-${key}`} aria-selected={section === key} tabIndex={section === key ? 0 : -1} key={key} onClick={() => setSection(key)} onKeyDown={event => { const keys = ['ai', 'resources', 'experience'] as const; const next = event.key === 'ArrowRight' ? (index + 1) % 3 : event.key === 'ArrowLeft' ? (index + 2) % 3 : event.key === 'Home' ? 0 : event.key === 'End' ? 2 : -1; if (next >= 0) { event.preventDefault(); setSection(keys[next]); document.getElementById(`portal-tab-${keys[next]}`)?.focus() } }}><Icon size={17} />{t(key === 'ai' ? 'builtin.title' : key === 'resources' ? 'resources.title' : 'settings.experienceTitle')}</button>
        })}
      </div>
      <p className="portal-settings-section-note"><span>{t(section === 'experience' ? 'settings.saveTogether' : 'settings.publishRequired')}</span>{t(section === 'experience' ? 'settings.experienceTabHint' : section === 'ai' ? 'settings.aiTabHint' : 'settings.resourceTabHint')}</p>
      <div id="portal-panel-ai" role="tabpanel" aria-labelledby="portal-tab-ai" hidden={section !== 'ai'} className="portal-settings-panel"><BuiltinAgentPanel tenantId={tenant.id} onSummary={acceptAiSummary} /></div>
      <div id="portal-panel-resources" role="tabpanel" aria-labelledby="portal-tab-resources" hidden={section !== 'resources'} className="portal-settings-panel"><PortalResourcesPanel tenantId={tenant.id} onSummary={acceptResourceSummary} /></div>
      <section id="portal-panel-experience" role="tabpanel" aria-labelledby="portal-tab-experience" hidden={section !== 'experience'} className="portal-settings-panel portal-experience">
      {notice && <p className="assistants-notice" role="status">{notice}</p>}
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="portal-experience-grid"><fieldset className="detail-card portal-experience-card portal-brand-card" disabled={!canEdit || saving}>
        <legend><Palette size={18} /><span>{t('settings.brand.title')}</span></legend>
        <p className="wizard-muted">{t('settings.brand.hint')}</p>
        <label className="kb-field"><span>{t('settings.brand.name')}</span><input maxLength={50} onChange={(event) => change('portal_name', event.target.value)} placeholder={t('settings.brand.namePlaceholder', { tenant: tenant.name })} value={form.portal_name} /></label>
        <div className="portal-app-row">
          <label className="kb-field">
            <span>{t('settings.brand.audience')}</span>
            <select onChange={(event) => change('default_audience', event.target.value as Settings['default_audience'])} value={form.default_audience}>
              <option value="all">{t('audience.all')}</option>
              <option value="orgs">{t('audience.orgs')}</option>
              <option value="admins">{t('audience.admins')}</option>
            </select>
          </label>


        </div>
      </fieldset>
      {GROUPS.map((group) => (
        <fieldset className={`detail-card portal-experience-card portal-experience-${group.key}`} disabled={!canEdit || saving} key={group.key}>
          <legend><group.icon size={18} /><span>{t(`settings.${group.key}.title`)}</span></legend>
          <p className="wizard-muted">{t(`settings.${group.key}.hint`)}</p>
          <ul className="portal-switches">
            {group.switches.map((key) => (
              <li key={key}>
                <label>
                  <input className="portal-settings-toggle" role="switch" checked={Boolean(form[key])} onChange={(event) => change(key, event.target.checked as never)} type="checkbox" />
                  <span><strong>{t(`settings.switch.${key}.label`)}</strong><small>{t(`settings.switch.${key}.hint`)}</small></span>
                </label>
              </li>
            ))}
          </ul>
        </fieldset>
      ))}
      <fieldset className="detail-card portal-experience-card portal-history-card" disabled={!canEdit || saving}>
        <legend><Archive size={18} /><span>{t('settings.delisted.title')}</span></legend>
        <p className="wizard-muted">{t('settings.delisted.hint')}</p>
        <label className="kb-field">
          <select aria-label={t('settings.delisted.title')} onChange={(event) => change('delisted_history', event.target.value as Settings['delisted_history'])} value={form.delisted_history}>
            <option value="readonly">{t('settings.delisted.readonly')}</option>
            <option value="hidden">{t('settings.delisted.hidden')}</option>
          </select>
        </label>
      </fieldset></div>
      <footer className="portal-settings-save-bar"><div><strong>{t('settings.experienceTitle')}</strong><span role="status">{dirty ? t('settings.unsaved') : t('settings.upToDate')}</span></div>{canEdit && <button className="primary-button" disabled={saving || !dirty} onClick={() => void save()} type="button"><Save size={16} />{saving ? t('saving') : t('settings.save')}</button>}</footer>
      </section>
    </div>
  )
}
