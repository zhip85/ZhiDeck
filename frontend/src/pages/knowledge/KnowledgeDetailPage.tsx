import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { ArrowLeft } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation, useParams, useSearchParams } from 'react-router-dom'
import { ApiRequestError, apiRequest } from '../../api'
import type { TenantMembership } from '../../types'
import type { RegistryEntry, RegistryList } from '../capabilities/types'
import { DocumentsTab } from './DocumentsTab'
import { FaqTab } from './FaqTab'
import { RetrievalTestPanel } from './RetrievalTestPanel'
import type { RetrievalSettings } from './RetrievalTestPanel'
import type { KnowledgeBase } from './types'

const MAX_EXAMPLES = 10
const MAX_INTENT = 500
const lines = (text: string) => text.split('\n').map((line) => line.trim()).filter(Boolean)
// An empty optional number means "not set" (FAQ threshold follows the retrieval threshold).
const optionalNumber = (value: string | null) => (value === null || value.trim() === '' ? null : Number(value))

const EMBEDDINGS = ['bge-m3', 'text-embedding-3-large', 'cohere-embed-v3'] as const
const CHUNKINGS = ['semantic', 'fixed_512', 'by_heading'] as const

/** Knowledge base detail (KNW-020–022) and its settings view (KNW-032). Documents (T-031) and FAQ (T-032) tabs. */
export function KnowledgeDetailPage({ tenant }: { tenant: TenantMembership }) {
  const { t } = useTranslation('knowledge')
  const { t: tc } = useTranslation('capabilities')
  const { kbId } = useParams()
  const location = useLocation()
  const [search] = useSearchParams()
  const settingsView = search.get('view') === 'settings'
  const canEdit = tenant.access_mode === 'full' && tenant.permissions.includes('knowledge:edit')
  const [kb, setKb] = useState<KnowledgeBase | null>(null)
  const [form, setForm] = useState<KnowledgeBase | null>(null)
  const [tab, setTab] = useState<'documents' | 'faq'>('documents')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState((location.state as { notice?: string } | null)?.notice ?? '')
  const [saving, setSaving] = useState(false)
  const [confirmReindex, setConfirmReindex] = useState(false)
  // The intent description and example phrasings live on the capability registry entry of this knowledge base (what the router reads).
  const canSeeIntent = tenant.permissions.includes('capabilities:view')
  const canEditIntent = tenant.access_mode === 'full' && tenant.permissions.includes('capabilities:edit')
  const [entry, setEntry] = useState<RegistryEntry | null>(null)
  const [examples, setExamples] = useState('')
  const [mergeLegacy, setMergeLegacy] = useState(false)  // fold an older separate intent description into the description and clear it

  const load = useCallback(() => {
    apiRequest<KnowledgeBase>(`/api/v1/knowledge-bases/${kbId}`, {}, tenant.id)
      .then((result) => { setKb(result); setForm(result); setError('') })
      .catch((requestError: Error) => setError(requestError.message || t('loadFailed')))
  }, [kbId, tenant.id, t])
  useEffect(() => { load() }, [load])
  const fetchEntry = useCallback(async () => {
    const result = await apiRequest<RegistryList>(`/api/v1/registry/entries?source_id=${encodeURIComponent(kbId ?? '')}`, {}, tenant.id)
    return result.items.find((item) => item.kind === 'kb') ?? null
  }, [kbId, tenant.id])
  const loadEntry = useCallback(() => {
    if (!settingsView || !canSeeIntent || !kbId) return
    fetchEntry()
      .then((found) => { setEntry(found); setMergeLegacy(false); setExamples((found?.intent_examples ?? []).join('\n')) })
      .catch(() => setEntry(null))
  }, [settingsView, canSeeIntent, kbId, fetchEntry])
  useEffect(() => { loadEntry() }, [loadEntry])
  // Dataset work runs in the Worker, so follow the sync state until it settles.
  useEffect(() => {
    if (!kb || (kb.sync_status !== 'pending' && !kb.reindexing)) return
    const timer = window.setTimeout(load, 3000)
    return () => window.clearTimeout(timer)
  }, [kb, load])

  if (error && !kb) return <section className="knowledge-page"><Link className="back-link" to="/knowledge"><ArrowLeft size={14} /> {t('backToAll')}</Link><p className="form-error" role="alert">{error}</p></section>
  if (!kb || !form) return <section className="knowledge-page"><p>{t('loading')}</p></section>

  const isFaq = kb.kb_type === 'faq'
  const indexChanged = !isFaq && form.kb_type === 'standard' && (form.embedding_model !== kb.embedding_model || form.chunking !== kb.chunking)
  const set = <K extends keyof KnowledgeBase>(key: K, value: KnowledgeBase[K]) => setForm({ ...form, [key]: value })
  const kbDirty = form.name !== kb.name || form.description !== kb.description || form.language !== kb.language || form.kb_type !== kb.kb_type
    || form.embedding_model !== kb.embedding_model || form.chunking !== kb.chunking || Number(form.retrieval_threshold) !== Number(kb.retrieval_threshold)
    || form.retrieval_method !== kb.retrieval_method || Number(form.hybrid_vector_weight) !== Number(kb.hybrid_vector_weight)
    || optionalNumber(form.faq_threshold) !== optionalNumber(kb.faq_threshold) || Number(form.faq_margin) !== Number(kb.faq_margin)
  // For a knowledge base the description is the one text both people and the router read; only the example phrasings are kept apart.
  const legacyIntent = entry?.intent_description.trim() ?? ''
  const intentDirty = entry !== null && (mergeLegacy || lines(examples).join('\n') !== entry.intent_examples.join('\n'))
  const tooManyExamples = lines(examples).length > MAX_EXAMPLES
  const dirty = kbDirty || intentDirty

  async function save(event: FormEvent, reindexConfirmed = false) {
    event.preventDefault()
    if (!form || !kb) return
    if (kbDirty && indexChanged && kb.docs_count > 0 && !reindexConfirmed) {
      setConfirmReindex(true)
      return
    }
    if (tooManyExamples) return
    setConfirmReindex(false)
    setSaving(true)
    setError('')
    try {
      if (kbDirty) {
        await apiRequest(`/api/v1/knowledge-bases/${kb.id}`, {
          method: 'PUT',
          body: JSON.stringify({
            name: form.name, description: form.description, language: form.language, kb_type: form.kb_type,
            embedding_model: form.embedding_model, chunking: form.chunking, retrieval_threshold: form.retrieval_threshold,
            retrieval_method: form.retrieval_method, hybrid_vector_weight: form.hybrid_vector_weight,
            faq_threshold: optionalNumber(form.faq_threshold), faq_margin: form.faq_margin,
            row_version: kb.row_version, confirm_reindex: reindexConfirmed,
          }),
        }, tenant.id)
      }
      if (intentDirty && entry) {
        try {
          // Saving the knowledge base re-derives its registry entry, so take the current version before writing the intent.
          const current = (kbDirty ? await fetchEntry() : entry) ?? entry
          await apiRequest(`/api/v1/registry/entries/${current.id}`, {
            method: 'PUT',
            body: JSON.stringify({
              intent_description: mergeLegacy ? '' : current.intent_description, intent_examples: lines(examples), direct_enabled: current.direct_enabled, direct_output: current.direct_output,
              timeout_ms: current.timeout_ms, retry: current.retry, row_version: current.row_version,
            }),
          }, tenant.id)
        } catch (intentError) {
          load(); loadEntry()
          setError(t('kbSettings.intentFailed', { message: intentError instanceof Error ? intentError.message : t('actionFailed') }))
          return
        }
      }
      setNotice(kbDirty && form.kb_type !== kb.kb_type ? t(form.kb_type === 'faq' ? 'switchedToFaq' : 'switchedToStandard') : t('settingsSaved'))
      load(); loadEntry()
    } catch (requestError) {
      if (requestError instanceof ApiRequestError && requestError.code === 'conflict.stale') load()
      setError(requestError instanceof Error ? requestError.message : t('actionFailed'))
    } finally {
      setSaving(false)
    }
  }

  async function retrySync() {
    try {
      await apiRequest(`/api/v1/knowledge-bases/${kb?.id}/retry-sync`, { method: 'POST' }, tenant.id)
      setNotice(t('retryQueued'))
      load()
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('actionFailed'))
    }
  }

  return (
    <section className="knowledge-page">
      <Link className="back-link" to="/knowledge"><ArrowLeft size={14} /> {t('backToAll')}</Link>
      <div className="page-heading">
        <div>
          <p className="section-kicker">{isFaq ? 'FAQ KNOWLEDGE BASE' : 'KNOWLEDGE BASE'}</p>
          <h1>{kb.name}</h1>
          <p>{kb.description || t('detailDefaultDescription')}</p>
        </div>
        {!settingsView && (
          <div className="knowledge-badges">
            <span className="assistant-status">{t(`type.${kb.kb_type}`)}</span>
            <span className="assistant-status">{t(`engine.${kb.engine}`)}</span>
            <span className={`assistant-status knowledge-status-${kb.status}`}>{t(`status.${kb.status}`)}</span>
            <Link className="text-button" to={`/knowledge/${kb.id}?view=settings`}>{t('menuSettings')}</Link>
          </div>
        )}
      </div>
      {notice && <p className="assistants-notice" role="status">{notice}</p>}
      {error && <p className="form-error" role="alert">{error}</p>}
      {kb.sync_status !== 'synced' && (
        <div className={`knowledge-sync-banner ${kb.sync_status}`} role="status">
          <span>{t(`syncLong.${kb.sync_status}`)}{kb.sync_error ? `：${kb.sync_error}` : ''}</span>
          {canEdit && (kb.sync_status === 'failed' || kb.sync_status === 'not_configured') && <button className="text-button" onClick={() => void retrySync()} type="button">{t('retrySync')}</button>}
        </div>
      )}

      {!settingsView && (
        <>
          <div className="knowledge-tabs" role="tablist">
            {!isFaq && <button aria-selected={tab === 'documents'} onClick={() => setTab('documents')} role="tab" type="button">{t('tabDocuments', { count: kb.docs_count })}</button>}
            <button aria-selected={isFaq || tab === 'faq'} onClick={() => setTab('faq')} role="tab" type="button">{t('tabFaq', { count: kb.faq_count })}</button>
          </div>
          {!isFaq && tab === 'documents'
            ? <DocumentsTab kbId={kb.id} onChanged={load} tenant={tenant} />
            : <FaqTab kbId={kb.id} onChanged={load} tenant={tenant} />}
        </>
      )}

      {settingsView && (
        <div className="kb-settings">
          <form className="kb-settings-main" onSubmit={(event) => void save(event)}>
            <section className="kb-card">
              <header><h2>{t('kbSettings.basics')}</h2><p>{t('kbSettings.basicsHint')}</p></header>
              <label className="kb-field"><span>{t('name')}</span><input disabled={!canEdit} maxLength={50} onChange={(event) => set('name', event.target.value)} required value={form.name} /></label>
              <label className="kb-field">
                <span>{t('description')}<small className="kb-count">{form.description.length}/{MAX_INTENT}</small></span>
                <textarea disabled={!canEdit} maxLength={MAX_INTENT} onChange={(event) => set('description', event.target.value)} placeholder={tc('routing.guide.kb.placeholder')} rows={4} value={form.description} />
                <small className="kb-intent-actions">
                  <span>{t('kbSettings.descriptionHint')}</span>
                  {canEdit && !form.description.trim() && <button className="text-button" onClick={() => set('description', tc('routing.guide.kb.template', { name: form.name }).slice(0, MAX_INTENT))} type="button">{tc('routing.useTemplate')}</button>}
                </small>
              </label>
              <div className="kb-card-grid">
                <label className="kb-field"><span>{t('languageLabel')}</span>
                  <select disabled={!canEdit} onChange={(event) => set('language', event.target.value as KnowledgeBase['language'])} value={form.language}>
                    {(['multilingual', 'zh-CN', 'en'] as const).map((value) => <option key={value} value={value}>{t(`language.${value}`)}</option>)}
                  </select>
                </label>
                <label className="kb-field"><span>{t('typeLabel')}</span>
                  <select disabled={!canEdit} onChange={(event) => set('kb_type', event.target.value as KnowledgeBase['kb_type'])} value={form.kb_type}>
                    <option value="standard">{t('type.standard')}</option>
                    <option disabled={kb.docs_count > 0} value="faq">{t('type.faq')}</option>
                  </select>
                  <small>{kb.docs_count > 0 ? t('typeBlocked', { count: kb.docs_count }) : t('typeSwitchHint')}</small>
                </label>
              </div>
            </section>

            {form.kb_type === 'standard' && (
              <section className="kb-card">
                <header><h2>{t('kbSettings.index')}</h2><p>{t('kbSettings.indexHint')}</p></header>
                <div className="kb-card-grid">
                  <label className="kb-field"><span>{t('embedding')}</span>
                    <select disabled={!canEdit} onChange={(event) => set('embedding_model', event.target.value as KnowledgeBase['embedding_model'])} value={form.embedding_model}>
                      {EMBEDDINGS.map((value) => <option key={value} value={value}>{value}</option>)}
                    </select>
                  </label>
                  <label className="kb-field"><span>{t('chunkingLabel')}</span>
                    <select disabled={!canEdit} onChange={(event) => set('chunking', event.target.value as KnowledgeBase['chunking'])} value={form.chunking}>
                      {CHUNKINGS.map((value) => <option key={value} value={value}>{t(`chunking.${value}`)}</option>)}
                    </select>
                  </label>
                </div>
                {indexChanged && <p className="kb-callout" role="note">{t('reindexNote')}</p>}
              </section>
            )}

            <section className="kb-card">
              <header><h2>{t('kbSettings.retrieval')}</h2><p>{t('kbSettings.retrievalHint')}</p></header>
              <label className="kb-field"><span>{t('threshold')}</span>
                <span className="knowledge-threshold">
                  <input aria-label={t('threshold')} disabled={!canEdit} max={1} min={0} onChange={(event) => set('retrieval_threshold', event.target.value)} step={0.01} type="range" value={form.retrieval_threshold} />
                  <input aria-label={t('threshold')} disabled={!canEdit} max={1} min={0} onChange={(event) => set('retrieval_threshold', event.target.value)} step={0.01} type="number" value={form.retrieval_threshold} />
                </span>
                <small>{t('kbSettings.thresholdHelp')}</small>
              </label>
              <div className="kb-card-grid">
                <label className="kb-field"><span>{t('kbSettings.retrievalMethod')}</span>
                  <select disabled={!canEdit} onChange={(event) => set('retrieval_method', event.target.value as KnowledgeBase['retrieval_method'])} value={form.retrieval_method}>
                    {(['semantic', 'keyword', 'hybrid'] as const).map((value) => <option key={value} value={value}>{t(`kbSettings.method.${value}`)}</option>)}
                  </select>
                  <small>{t('kbSettings.methodHelp')}</small>
                </label>
                {form.retrieval_method === 'hybrid' && (
                  <label className="kb-field"><span>{t('kbSettings.hybridWeight')}</span>
                    <input disabled={!canEdit} max={1} min={0} onChange={(event) => set('hybrid_vector_weight', event.target.value)} step={0.01} type="number" value={form.hybrid_vector_weight} />
                    <small>{t('kbSettings.hybridWeightHelp')}</small>
                  </label>
                )}
                <label className="kb-field"><span>{t('kbSettings.faqThreshold')}</span>
                  <input disabled={!canEdit} max={1} min={0} onChange={(event) => set('faq_threshold', event.target.value === '' ? null : event.target.value)} step={0.01} type="number" value={form.faq_threshold ?? ''} />
                  <small>{t('kbSettings.faqThresholdHelp')}</small>
                </label>
                <label className="kb-field"><span>{t('kbSettings.faqMargin')}</span>
                  <input disabled={!canEdit} max={1} min={0} onChange={(event) => set('faq_margin', event.target.value)} step={0.01} type="number" value={form.faq_margin} />
                  <small>{t('kbSettings.faqMarginHelp')}</small>
                </label>
              </div>
            </section>

            <RetrievalTestPanel
              kbId={kb.id}
              onAdopt={(values: RetrievalSettings) => { setForm({ ...form, ...values }); setNotice(t('retrievalTest.useSettingsHint')) }}
              settings={{
                retrieval_method: form.retrieval_method, hybrid_vector_weight: form.hybrid_vector_weight,
                retrieval_threshold: form.retrieval_threshold, faq_threshold: form.faq_threshold, faq_margin: form.faq_margin,
              }}
              tenant={tenant}
            />

            {canSeeIntent && (
              <section className="kb-card">
                <header><h2>{tc('routing.title')}</h2><p>{t('kbSettings.intentHint')}</p></header>
                {entry === null ? <p className="wizard-muted">{t('kbSettings.intentPending')}</p> : (
                  <>
                    <p className="kb-callout kb-guide">{tc('routing.guide.kb.hint')}</p>
                    {legacyIntent && !mergeLegacy && (
                      <div className="kb-callout" role="note">
                        <p>{t('kbSettings.legacyIntent', { text: legacyIntent })}</p>
                        {canEdit && canEditIntent && <button className="text-button" onClick={() => { set('description', [form.description.trim(), legacyIntent].filter(Boolean).join('\n').slice(0, MAX_INTENT)); setMergeLegacy(true) }} type="button">{t('kbSettings.legacyMerge')}</button>}
                      </div>
                    )}
                    <label className="kb-field">
                      <span>{tc('registry.dialog.examples')}<small className={tooManyExamples ? 'kb-count form-error' : 'kb-count'}>{lines(examples).length}/{MAX_EXAMPLES}</small></span>
                      <textarea disabled={!canEditIntent} onChange={(event) => setExamples(event.target.value)} placeholder={tc('routing.guide.kb.examples')} rows={5} value={examples} />
                      <small>{tc('registry.dialog.examplesHint', { max: MAX_EXAMPLES })}</small>
                    </label>
                  </>
                )}
              </section>
            )}

            <div className="kb-savebar">
              {canEdit ? (
                <>
                  <span className={dirty ? 'kb-dirty' : ''}>{dirty ? t('kbSettings.unsaved') : t('kbSettings.noChanges')}</span>
                  <div>
                    <button className="secondary-button" disabled={!dirty || saving} onClick={() => setForm(kb)} type="button">{t('kbSettings.restore')}</button>
                    <button className="primary-button" disabled={!dirty || saving || !form.name.trim() || tooManyExamples} type="submit">{saving ? t('saving') : t('save')}</button>
                  </div>
                </>
              ) : <span>{t('readOnly')}</span>}
            </div>

            {confirmReindex && (
              <div className="modal-backdrop" onClick={() => setConfirmReindex(false)} role="presentation">
                <div aria-labelledby="reindex-title" aria-modal="true" className="create-modal" onClick={(event) => event.stopPropagation()} role="dialog">
                  <h2 id="reindex-title">{t('reindexTitle')}</h2>
                  <p>{t('reindexBody', { count: kb.docs_count })}</p>
                  <div className="plans-actions">
                    <button className="text-button" onClick={() => setConfirmReindex(false)} type="button">{t('cancel')}</button>
                    <button className="primary-button" onClick={(event) => void save(event, true)} type="button">{t('reindexConfirm')}</button>
                  </div>
                </div>
              </div>
            )}
          </form>

        </div>
      )}
    </section>
  )
}
