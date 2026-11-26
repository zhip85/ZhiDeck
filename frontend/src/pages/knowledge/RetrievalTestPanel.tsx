import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiRequestError, apiRequest } from '../../api'
import type { TenantMembership } from '../../types'
import type { KnowledgeBase } from './types'

export type RetrievalSettings = Pick<KnowledgeBase, 'retrieval_method' | 'hybrid_vector_weight' | 'retrieval_threshold' | 'faq_threshold' | 'faq_margin'>

type Hit = {
  kind: 'faq' | 'document'
  kb_name: string
  document_name: string
  chunk_id: string
  text: string
  score: number
  threshold: number
  above_threshold: boolean
}

type TestResult = {
  retrieval_method: RetrievalSettings['retrieval_method']
  elapsed_ms: number
  faq_direct: { would_answer: boolean; reason: 'no_faq_hits' | 'below_threshold' | 'margin_too_small' | 'direct_answer' }
  faq_hits: Hit[]
  document_hits: Hit[]
}

/** Sends the form's current values as one-off overrides; nothing here is saved until the user saves the settings form. */
export function RetrievalTestPanel({ kbId, tenant, settings, onAdopt }: {
  kbId: string
  tenant: TenantMembership
  settings: RetrievalSettings
  onAdopt: (values: RetrievalSettings) => void
}) {
  const { t } = useTranslation('knowledge')
  const [query, setQuery] = useState('')
  const [draft, setDraft] = useState<RetrievalSettings>(settings)
  const [result, setResult] = useState<TestResult | null>(null)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState('')

  const resetDraft = () => setDraft(settings)
  const update = <K extends keyof RetrievalSettings>(key: K, value: RetrievalSettings[K]) => setDraft({ ...draft, [key]: value })

  async function run() {
    setRunning(true)
    setError('')
    try {
      const body = {
        query: query.trim(),
        retrieval_method: draft.retrieval_method,
        hybrid_vector_weight: draft.hybrid_vector_weight,
        threshold: draft.retrieval_threshold,
        // An empty FAQ threshold is sent as null, which means "follow the retrieval threshold".
        faq_threshold: draft.faq_threshold && draft.faq_threshold.trim() !== '' ? draft.faq_threshold : null,
        faq_margin: draft.faq_margin,
      }
      setResult(await apiRequest<TestResult>(`/api/v1/knowledge-bases/${kbId}/retrieval-test`, { method: 'POST', body: JSON.stringify(body) }, tenant.id))
    } catch (requestError) {
      setResult(null)
      if (requestError instanceof ApiRequestError && requestError.code === 'knowledge.rate_limited') setError(t('retrievalTest.rateLimited'))
      else if (requestError instanceof ApiRequestError && requestError.code === 'knowledge.not_indexed') setError(t('retrievalTest.notIndexed'))
      else setError(requestError instanceof Error ? requestError.message : t('actionFailed'))
    } finally {
      setRunning(false)
    }
  }

  const keyword = draft.retrieval_method === 'keyword'
  const hitList = (hits: Hit[]) => hits.length === 0
    ? <p className="wizard-muted">{t('retrievalTest.noHits')}</p>
    : (
      <ul className="retrieval-test-hits">
        {hits.map((hit) => (
          <li key={hit.chunk_id}>
            <div className="retrieval-test-hit-head">
              <strong>{hit.document_name}</strong>
              <span>{hit.score.toFixed(3)}</span>
              <small>{keyword ? t('retrievalTest.notApplicable') : hit.above_threshold ? t('retrievalTest.aboveThreshold') : t('retrievalTest.belowThreshold')}</small>
            </div>
            <p>{hit.text}</p>
          </li>
        ))}
      </ul>
    )

  return (
    <section className="kb-card retrieval-test">
      <header><h2>{t('retrievalTest.title')}</h2><p>{t('retrievalTest.hint')}</p></header>
      <div className="retrieval-test-form">
        <label className="kb-field"><span>{t('retrievalTest.query')}</span>
          <input maxLength={500} onChange={(event) => setQuery(event.target.value)} onKeyDown={(event) => { if (event.key === 'Enter' && query.trim() && !running) { event.preventDefault(); void run() } }} value={query} />
        </label>
        <div className="kb-card-grid">
          <label className="kb-field"><span>{t('kbSettings.retrievalMethod')}</span>
            <select onChange={(event) => update('retrieval_method', event.target.value as RetrievalSettings['retrieval_method'])} value={draft.retrieval_method}>
              {(['semantic', 'keyword', 'hybrid'] as const).map((value) => <option key={value} value={value}>{t(`kbSettings.method.${value}`)}</option>)}
            </select>
          </label>
          <label className="kb-field"><span>{t('threshold')}</span>
            <input max={1} min={0} onChange={(event) => update('retrieval_threshold', event.target.value)} step={0.01} type="number" value={draft.retrieval_threshold} />
          </label>
          {draft.retrieval_method === 'hybrid' && (
            <label className="kb-field"><span>{t('kbSettings.hybridWeight')}</span>
              <input max={1} min={0} onChange={(event) => update('hybrid_vector_weight', event.target.value)} step={0.01} type="number" value={draft.hybrid_vector_weight} />
            </label>
          )}
          <label className="kb-field"><span>{t('kbSettings.faqThreshold')}</span>
            <input max={1} min={0} onChange={(event) => update('faq_threshold', event.target.value)} step={0.01} type="number" value={draft.faq_threshold ?? ''} />
          </label>
          <label className="kb-field"><span>{t('kbSettings.faqMargin')}</span>
            <input max={1} min={0} onChange={(event) => update('faq_margin', event.target.value)} step={0.01} type="number" value={draft.faq_margin} />
          </label>
        </div>
        <div className="retrieval-test-actions">
          <button className="secondary-button" onClick={resetDraft} type="button">{t('retrievalTest.resetToForm')}</button>
          <button className="secondary-button" onClick={() => onAdopt(draft)} type="button">{t('retrievalTest.useSettings')}</button>
          <button className="primary-button" disabled={running || !query.trim()} onClick={() => void run()} type="button">{running ? t('retrievalTest.running') : t('retrievalTest.run')}</button>
        </div>
        <p className="wizard-muted">{t('retrievalTest.useSettingsHint')}</p>
      </div>

      {error && <p className="form-error" role="alert">{error}</p>}
      {result && (
        <div className="retrieval-test-result" role="status">
          <p>{t('retrievalTest.elapsed', { ms: result.elapsed_ms })}</p>
          <p><strong>{t('retrievalTest.faqDirect')}：</strong>{result.faq_direct.would_answer ? t('retrievalTest.faqDirectYes') : t('retrievalTest.faqDirectNo')}（{t(`retrievalTest.reason.${result.faq_direct.reason}`)}）</p>
          <h3>{t('retrievalTest.faqHits')}</h3>
          {hitList(result.faq_hits)}
          <h3>{t('retrievalTest.documentHits')}</h3>
          {hitList(result.document_hits)}
        </div>
      )}
    </section>
  )
}
