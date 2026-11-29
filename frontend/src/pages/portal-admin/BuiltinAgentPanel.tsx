import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'

type Preview = { effective: Config; changed: string[]; affected: Record<string, number>; changes: { field: string; before: Config[string]; after: Config[string]; before_source: string; after_source: string }[]; can_publish: boolean; validation_errors: { code: string; message: string }[]; model_ready: boolean | null; model_error: { code: string; message: string } | null }
type Config = Record<string, string | string[] | boolean | null>
type State = { platform_defaults: Config; platform_version: number; row_version: number; draft: Config; effective: Config; live_version_id: string | null; platform_version_id: string | null; can_edit: boolean; versions: { id: string; sequence: number; created_at: string }[]; model_options: { id: string; name: string }[] }
const fields = ['name', 'icon', 'welcome', 'input_placeholder', 'suggested_questions', 'answer_style', 'additional_prompt']

export function BuiltinAgentPanel({ tenantId }: { tenantId?: string }) {
  const { t } = useTranslation('portal')
  const [loaded, setLoaded] = useState<State | null>(null)
  const [draft, setDraft] = useState<Config>({})
  const [error, setError] = useState('')
  const [preview, setPreview] = useState<Preview | null>(null)
  const [question, setQuestion] = useState('')
  const [reply, setReply] = useState('')
  const [busy, setBusy] = useState(false)
  const path = tenantId ? '/api/v1/portal/agent' : '/api/v1/platform/portal-agent'
  const accept = (data: State) => { setLoaded(data); setDraft(data.draft); setPreview(null) }
  useEffect(() => { let active = true; apiRequest<State>(path, {}, tenantId).then(data => { if (active) accept(data) }).catch((failure: Error) => { if (active) setError(failure.message) }); return () => { active = false } }, [path, tenantId])
  const cleanConfig = () => ({ ...draft, ...(Array.isArray(draft.suggested_questions) ? { suggested_questions: draft.suggested_questions.filter(item => item.trim()) } : {}) })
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
  if (!loaded) return <p role={error ? 'alert' : 'status'}>{error || t('builtin.loading')}</p>
  const editable = loaded.can_edit && !busy
  const change = (key: string, value: Config[string]) => { setPreview(null); setDraft(current => ({ ...current, [key]: value })) }
  return <section className="detail-card portal-builtin-agent">
    <h2>{t('builtin.title')}</h2><p>{t('builtin.hint')}</p><p>{t('builtin.platformVersion', { version: loaded.platform_version })}</p>
    {error && <p className="form-error" role="alert">{error}</p>}
    <fieldset disabled={!editable}>
      {tenantId && <label className="kb-field"><span>{t('builtin.mode')}</span><select value={String(draft.mode ?? loaded.effective.mode ?? 'builtin')} onChange={e => change('mode', e.target.value)}><option value="builtin">{t('builtin.builtin')}</option><option value="legacy_assistant">{t('builtin.legacy')}</option></select></label>}
      {(tenantId ? fields : fields.map(f => f === 'additional_prompt' ? 'base_prompt' : f)).map(key => {
        const overridden = Object.hasOwn(draft, key)
        const value = draft[key] ?? (tenantId ? loaded.platform_defaults[key] : loaded.effective[key]) ?? ''
        return <label className="kb-field" key={key}><span>{t(`builtin.fields.${key}`)}</span>
          {tenantId && <span><input type="checkbox" checked={overridden} onChange={e => { if (e.target.checked) change(key, value); else { setPreview(null); setDraft(current => { const next = { ...current }; delete next[key]; return next }) } }} />{t(overridden ? 'builtin.custom' : 'builtin.inherit')}</span>}
          {key === 'icon' ? <select disabled={!!tenantId && !overridden} value={String(value)} onChange={e => change(key, e.target.value)}>{['sparkles', 'bot', 'briefcase'].map(icon => <option key={icon} value={icon}>{t(`builtin.icons.${icon}`)}</option>)}</select> : key === 'answer_style' ? <select disabled={!!tenantId && !overridden} value={String(value)} onChange={e => change(key, e.target.value)}>{['concise', 'balanced', 'detailed'].map(style => <option key={style} value={style}>{t(`settings.style.${style}`)}</option>)}</select> : <textarea disabled={!!tenantId && !overridden} maxLength={key === 'additional_prompt' ? 3900 : key.includes('prompt') ? 4000 : key === 'welcome' ? 500 : key === 'suggested_questions' ? 1200 : key === 'name' ? 50 : key === 'icon' ? 40 : 100} value={Array.isArray(value) ? value.join('\n') : String(value)} onChange={e => change(key, key === 'suggested_questions' ? e.target.value.split('\n') : e.target.value)} />}
        </label>
      })}
      <label className="kb-field"><span>{t('builtin.model')}</span><select value={tenantId && !Object.hasOwn(draft, 'model_id') ? 'inherit' : String(draft.model_id ?? '')} onChange={e => { const value = e.target.value; if (value === 'inherit') { setPreview(null); setDraft(current => { const next = { ...current }; delete next.model_id; return next }) } else { change('model_id', value || null); if (!tenantId) change('model_policy', value ? 'prefer_model' : 'tenant_default') } }}>
        {tenantId && <option value="inherit">{t('builtin.inherit')}</option>}<option value="">{t('builtin.tenantModel')}</option>{loaded.model_options.map(model => <option key={model.id} value={model.id}>{model.name}</option>)}
      </select></label>
      <button type="button" className="secondary-button" onClick={() => void inspect()}>{t('builtin.preview')}</button>
      <button type="button" className="secondary-button" disabled={!dirty} onClick={() => void write()}>{t('builtin.saveDraft')}</button>
      <button type="button" className="primary-button" disabled={dirty || loaded.row_version === 0 || preview?.can_publish === false} onClick={() => void write(true)}>{t('builtin.publish')}</button>
    </fieldset>
    {preview && <section><h3>{t('builtin.preview')}</h3><p>{String(preview.effective.name ?? '')}</p>
      {preview.model_ready !== null && <p role="status">{t(preview.model_ready ? 'builtin.modelReady' : 'builtin.notReady')}</p>}
      {preview.validation_errors.map(error => <p role="alert" className="form-error" key={error.code}>{showError(error)}</p>)}
      {preview.changes.map(item => <section key={item.field}><h4>{t(`builtin.fields.${item.field}`, { defaultValue: item.field })}{preview.affected[item.field] !== undefined && ` · ${t('builtin.affected', { count: preview.affected[item.field] })}`}</h4>
        <p>{t('builtin.before')} · {t(item.before_source === 'enterprise' ? 'builtin.custom' : 'builtin.inherit')}</p><pre className="portal-agent-preview-value">{showValue(item.before)}</pre>
        <p>{t('builtin.after')} · {t(item.after_source === 'enterprise' ? 'builtin.custom' : 'builtin.inherit')}</p><pre className="portal-agent-preview-value">{showValue(item.after)}</pre>
      </section>)}
    </section>}
    {tenantId && <fieldset disabled={!editable}><legend>{t('builtin.test')}</legend><p>{t('builtin.testHint')}</p><textarea value={question} maxLength={4000} onChange={e => setQuestion(e.target.value)} aria-label={t('builtin.testQuestion')} /><button type="button" disabled={!question.trim()} onClick={() => void inspect(true)}>{t('builtin.test')}</button>{reply && <p role="status">{reply}</p>}</fieldset>}
    <h3>{t('builtin.effective')}</h3><p>{String(loaded.effective.name)} · {t(`settings.style.${loaded.effective.answer_style}`)}</p><p>{String(loaded.effective.welcome ?? '')}</p>
    <h3>{t('builtin.history')}</h3>{loaded.versions.map(version => <div key={version.id}>{version.sequence} · {new Date(version.created_at).toLocaleString()} <button type="button" disabled={!editable || dirty} onClick={() => { if (window.confirm(t('builtin.confirmRollback'))) void write(true, version.id) }}>{t('builtin.rollback')}</button></div>)}
  </section>
}
