import { Sparkles, History, MessageSquareText } from 'lucide-react'
import { useEffect, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { ConfirmDialog } from '../../components/ConfirmDialog'

type Preview = { effective: Config; changed: string[]; affected: Record<string, number>; changes: { field: string; before: Config[string]; after: Config[string]; before_source: string; after_source: string }[]; can_publish: boolean; validation_errors: { code: string; message: string }[]; model_ready: boolean | null; model_error: { code: string; message: string } | null }
type Config = Record<string, string | string[] | boolean | null>
type State = { platform_defaults: Config; platform_version: number; row_version: number; draft: Config; effective: Config; live_version_id: string | null; platform_version_id: string | null; can_edit: boolean; versions: { id: string; sequence: number; created_at: string }[]; model_options: { id: string; name: string }[]; assistant_options?: { id: string; name: string }[] }
const fields = ['name', 'icon', 'welcome', 'input_placeholder', 'suggested_questions', 'answer_style', 'model_id', 'additional_prompt']

export function BuiltinAgentPanel({ tenantId, onSummary }: { tenantId?: string; onSummary?: (value: { published: boolean; publishedAt: string | null }) => void }) {
  const { t } = useTranslation('portal')
  const fieldPrefix = useId()
  const [loaded, setLoaded] = useState<State | null>(null)
  const [draft, setDraft] = useState<Config>({})
  const [error, setError] = useState('')
  const [preview, setPreview] = useState<Preview | null>(null)
  const [question, setQuestion] = useState('')
  const [reply, setReply] = useState('')
  const [busy, setBusy] = useState(false)
  const [loadAttempt, setLoadAttempt] = useState(0)
  const [rollback, setRollback] = useState<string | null>(null)
  const path = tenantId ? '/api/v1/portal/agent' : '/api/v1/platform/portal-agent'
  const accept = (data: State) => { setLoaded(data); setDraft(data.draft); setPreview(null) }
  useEffect(() => { let active = true; setError(''); apiRequest<State>(path, {}, tenantId).then(data => { if (active) accept(data) }).catch((failure: Error) => { if (active) setError(failure.message || t('loadFailed')) }); return () => { active = false } }, [path, tenantId, loadAttempt, t])
  useEffect(() => { if (loaded) { const latest = [...loaded.versions].sort((a, b) => b.sequence - a.sequence)[0]; onSummary?.({ published: Boolean(loaded.live_version_id || loaded.platform_version_id), publishedAt: latest?.created_at ?? null }) } }, [loaded, onSummary])
  const cleanConfig = () => ({ ...draft, ...(tenantId && (draft.mode ?? loaded?.effective.mode) === 'builtin' ? { legacy_assistant_id: null } : {}), ...(Array.isArray(draft.suggested_questions) ? { suggested_questions: draft.suggested_questions.filter(item => item.trim()) } : {}) })
  async function write(publish = false, rollback?: string) {
    if (!loaded) return
    setBusy(true); setError('')
    try {
      const data = await apiRequest<State>(publish ? `${path}/publish` : path, { method: publish ? 'POST' : 'PUT', body: JSON.stringify(publish ? { row_version: loaded.row_version, platform_version_id: loaded.platform_version_id, rollback_version_id: rollback ?? null } : { row_version: loaded.row_version, config: cleanConfig() }) }, tenantId)
      accept(data)
    } catch (failure) { setError(failure instanceof Error ? failure.message : String(failure)) } finally { setBusy(false) }
  }
  async function inspect(test = false) {
    if (!loaded) return
    setBusy(true); setError('')
    try {
      if (test) {
        const result = await apiRequest<{ content: string }>(`${path}/test`, { method: 'POST', body: JSON.stringify({ config: cleanConfig(), message: question }) }, tenantId)
        setReply(result.content)
      } else setPreview(await apiRequest(`${path}/preview`, { method: 'POST', body: JSON.stringify({ row_version: loaded.row_version, config: cleanConfig() }) }, tenantId))
    } catch (failure) { setError(failure instanceof Error ? failure.message : String(failure)) } finally { setBusy(false) }
  }
  const showValue = (value: Config[string] | undefined) => value === null || value === undefined || value === '' || (Array.isArray(value) && value.length === 0) ? t('builtin.emptyValue') : Array.isArray(value) ? value.join('\n') : String(value)
  const showError = (error: { code: string; message: string }) => t(`builtin.validation.${error.code.replaceAll('.', '_')}`, { defaultValue: error.message })
  const dirty = Boolean(loaded && JSON.stringify(draft) !== JSON.stringify(loaded.draft))
  useEffect(() => { if (!dirty) return; const guard = (event: BeforeUnloadEvent) => event.preventDefault(); window.addEventListener('beforeunload', guard); return () => window.removeEventListener('beforeunload', guard) }, [dirty])
  if (!loaded) return error ? <p role="alert">{error} <button className="text-button" type="button" onClick={() => setLoadAttempt(value => value + 1)}>{t('assistants:retry')}</button></p> : <p role="status">{t('builtin.loading')}</p>
  const editable = loaded.can_edit && !busy
  const change = (key: string, value: Config[string]) => { setPreview(null); setDraft(current => ({ ...current, [key]: value })) }
  return <div className="ai-editor-shell"><section className="detail-card portal-builtin-agent">
    <header className="ai-settings-section-heading"><div className="ai-settings-title"><span className="ai-settings-icon"><Sparkles size={24} /></span><div><h2>{t('builtin.title')}</h2><p>{t(tenantId ? 'builtin.hint' : 'builtin.platformHint')}</p></div></div><span className="ai-settings-version">{t('builtin.versionBadge', { version: loaded.platform_version })}</span></header>
    {error && <p className="form-error" role="alert">{error}</p>}
    <div className="ai-agent-layout"><fieldset className="ai-agent-form" disabled={!editable}>
      {tenantId && <label className="kb-field"><span>{t('builtin.mode')}</span><select value={String(draft.mode ?? loaded.effective.mode ?? 'builtin')} onChange={e => change('mode', e.target.value)}><option value="builtin">{t('builtin.builtin')}</option><option value="legacy_assistant">{t('builtin.legacy')}</option></select></label>}
      {tenantId && (draft.mode ?? loaded.effective.mode) === 'legacy_assistant' && <label className="kb-field ai-agent-field-wide"><span>{t('builtin.legacyAgent')}</span><select value={String(Object.hasOwn(draft, 'legacy_assistant_id') ? draft.legacy_assistant_id ?? '' : loaded.effective.legacy_assistant_id ?? '')} onChange={e => change('legacy_assistant_id', e.target.value || null)}><option value="">{t('builtin.chooseLegacyAgent')}</option>{(loaded.assistant_options ?? []).map(option => <option key={option.id} value={option.id}>{option.name}</option>)}</select><small>{t('builtin.legacyAgentHint')}</small></label>}
      {(tenantId ? fields : fields.map(f => f === 'additional_prompt' ? 'base_prompt' : f)).map(key => {
        if (key === 'model_id') return <label key="model_id" className="kb-field ai-agent-model-field"><span>{t('builtin.model')}</span><select value={tenantId && !Object.hasOwn(draft, 'model_id') ? 'inherit' : String(draft.model_id ?? '')} onChange={e => { const value = e.target.value; if (value === 'inherit') { setPreview(null); setDraft(current => { const next = { ...current }; delete next.model_id; return next }) } else { change('model_id', value || null); if (!tenantId) change('model_policy', value ? 'prefer_model' : 'tenant_default') } }}>
        {tenantId && <option value="inherit">{t('builtin.inherit')}</option>}<option value="">{t('builtin.tenantModel')}</option>{loaded.model_options.map(model => <option key={model.id} value={model.id}>{model.name}</option>)}
      </select></label>
        const overridden = Object.hasOwn(draft, key)
        const value = draft[key] ?? (tenantId ? loaded.platform_defaults[key] : loaded.effective[key]) ?? ''
        const fieldId = `${fieldPrefix}-${key}`
        return <div className={`kb-field ai-agent-field${key.includes('prompt') || key === 'suggested_questions' || key === 'welcome' || key === 'input_placeholder' ? ' ai-agent-field-wide' : ''}${key.includes('prompt') ? ' ai-agent-prompt-field' : ''}`} key={key}><div className="ai-agent-field-heading"><label htmlFor={fieldId}>{t(`builtin.fields.${key}`)}</label>
          {tenantId && <div className="ai-inheritance-control" role="group" aria-label={t('builtin.inheritanceFor', { field: t(`builtin.fields.${key}`) })}>
            <button type="button" aria-pressed={!overridden} onClick={() => { setPreview(null); setDraft(current => { const next = { ...current }; delete next[key]; return next }) }}>{t('builtin.inherit')}</button>
            <button type="button" aria-pressed={overridden} onClick={() => { if (!overridden) change(key, value) }}>{t('builtin.customShort')}</button>
          </div>}</div>
          {key === 'icon' ? <select id={fieldId} disabled={!!tenantId && !overridden} value={String(value)} onChange={e => change(key, e.target.value)}>{['sparkles', 'bot', 'briefcase'].map(icon => <option key={icon} value={icon}>{t(`builtin.icons.${icon}`)}</option>)}</select> : key === 'answer_style' ? <select id={fieldId} disabled={!!tenantId && !overridden} value={String(value)} onChange={e => change(key, e.target.value)}>{['concise', 'balanced', 'detailed'].map(style => <option key={style} value={style}>{t(`settings.style.${style}`)}</option>)}</select> : (key === 'name' || key === 'input_placeholder') ? <input id={fieldId} disabled={!!tenantId && !overridden} maxLength={key === 'name' ? 50 : 100} value={String(value)} onChange={e => change(key, e.target.value)} /> : <textarea id={fieldId} rows={key.includes('prompt') ? 5 : key === 'suggested_questions' ? 3 : key === 'welcome' ? 2 : 1} disabled={!!tenantId && !overridden} maxLength={key === 'additional_prompt' ? 3900 : key.includes('prompt') ? 4000 : key === 'welcome' ? 500 : key === 'suggested_questions' ? 1200 : key === 'name' ? 50 : key === 'icon' ? 40 : 100} value={Array.isArray(value) ? value.join('\n') : String(value)} onChange={e => change(key, key === 'suggested_questions' ? e.target.value.split('\n') : e.target.value)} />}
        </div>
      })}


    </fieldset><aside className="ai-agent-summary"><div className="ai-settings-card-heading"><h3><MessageSquareText size={18} />{t('builtin.effective')}</h3><p>{t('builtin.effectiveHint')}</p></div><div className="ai-agent-identity"><span className="ai-settings-icon"><Sparkles size={22} /></span><div><strong>{String(loaded.effective.name ?? '')}</strong><span>{t(`settings.style.${loaded.effective.answer_style}`)}</span></div></div><p className="ai-agent-welcome">{String(loaded.effective.welcome ?? '') || t('builtin.emptyValue')}</p><div className="ai-agent-placeholder">{String(loaded.effective.input_placeholder ?? '')}</div><div className="ai-agent-suggestions">{(Array.isArray(loaded.effective.suggested_questions) ? loaded.effective.suggested_questions : []).map((item, index) => <span key={index}>{item}</span>)}</div><p className="ai-agent-summary-note">{t('builtin.platformVersion', { version: loaded.platform_version })}</p></aside></div>
    {preview && <section className="ai-settings-preview"><h3>{t('builtin.preview')}</h3><p>{String(preview.effective.name ?? '')}</p>
      {preview.model_ready !== null && <p role="status">{t(preview.model_ready ? 'builtin.modelReady' : 'builtin.notReady')}</p>}
      {preview.validation_errors.map(error => <p role="alert" className="form-error" key={error.code}>{showError(error)}</p>)}
      {preview.changes.map(item => <section key={item.field}><h4>{t(`builtin.fields.${item.field}`, { defaultValue: item.field })}{preview.affected[item.field] !== undefined && ` · ${t('builtin.affected', { count: preview.affected[item.field] })}`}</h4>
        <p>{t('builtin.before')} · {t(item.before_source === 'enterprise' ? 'builtin.custom' : 'builtin.inherit')}</p><pre className="portal-agent-preview-value">{showValue(item.before)}</pre>
        <p>{t('builtin.after')} · {t(item.after_source === 'enterprise' ? 'builtin.custom' : 'builtin.inherit')}</p><pre className="portal-agent-preview-value">{showValue(item.after)}</pre>
      </section>)}
    </section>}
    {tenantId && <details className="ai-settings-history ai-agent-test"><summary>{t('builtin.test')}</summary><fieldset disabled={!editable}><legend>{t('builtin.test')}</legend><p>{t('builtin.testHint')}</p><textarea value={question} maxLength={4000} onChange={e => setQuestion(e.target.value)} aria-label={t('builtin.testQuestion')} /><button type="button" disabled={!question.trim()} onClick={() => void inspect(true)}>{t('builtin.test')}</button>{reply && <p role="status">{reply}</p>}</fieldset></details>}
    <details className="ai-settings-history"><summary><History size={17} />{t('builtin.history')}<span>{loaded.versions.length}</span></summary><div className="ai-settings-history-list">{!loaded.versions.length && <p>{t('builtin.noHistory')}</p>}{loaded.versions.map(version => <div className="ai-settings-history-row" key={version.id}><strong>v{version.sequence}</strong><time>{new Date(version.created_at).toLocaleString()}</time><button className="secondary-button" type="button" disabled={!editable || dirty} onClick={() => setRollback(version.id)}>{t('builtin.rollback')}</button></div>)}</div></details>
    {rollback && <ConfirmDialog title={t('builtin.rollback')} body={t('builtin.confirmRollback')} onCancel={() => setRollback(null)} onConfirm={async () => { await write(true, rollback); setRollback(null) }} />}
  </section><fieldset className="ai-publish-bar" disabled={!editable}><div className={`ai-publish-state${dirty ? ' is-dirty' : ''}`}><i /><div><strong>{t('builtin.title')}<span>{t('settings.draftToPublish')}</span></strong><small>{t(dirty ? 'settings.unsaved' : 'settings.upToDate')}</small></div></div>      <div className="ai-publish-actions"><button type="button" className="secondary-button" onClick={() => void inspect()}>{t('builtin.preview')}</button>
      <button type="button" className="secondary-button" disabled={!dirty} onClick={() => void write()}>{t('builtin.saveDraft')}</button>
      <button type="button" className="primary-button" disabled={dirty || loaded.row_version === 0 || preview?.can_publish === false} onClick={() => void write(true)}>{t('builtin.publish')}</button></div></fieldset></div>
}
