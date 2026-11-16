import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'

type Settings = { text_zh: string; text_en: string; position: string; im_prefix: string; positions: string[]; row_version: number; updated_by: string | null }
type Form = { text_zh: string; text_en: string; position: string; im_prefix: string }

const toForm = (settings: Settings): Form => ({ text_zh: settings.text_zh, text_en: settings.text_en, position: settings.position, im_prefix: settings.im_prefix })

/** The AI-generated label China-region tenants show on every reply (T-131): wording, where it sits on the bubble, and the IM text prefix. */
export function PlatformAiLabelPage() {
  const { t, i18n } = useTranslation('platform')
  const [settings, setSettings] = useState<Settings | null>(null)
  const [form, setForm] = useState<Form | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [saving, setSaving] = useState(false)

  const load = useCallback(async () => {
    try {
      const loaded = await apiRequest<Settings>('/api/v1/platform/ai-label')
      setSettings(loaded)
      setForm(toForm(loaded))
      setError('')
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('aiLabel.loadFailed'))
    }
  }, [t])

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial load
    void load()
  }, [load])

  if (!form || !settings) return <section className="settings-page"><p>{error || t('aiLabel.loading')}</p></section>

  const update = (patch: Partial<Form>) => { setForm({ ...form, ...patch }); setNotice('') }
  const dirty = JSON.stringify(form) !== JSON.stringify(toForm(settings))
  const sample = i18n.language.startsWith('zh') ? form.text_zh : form.text_en

  async function save() {
    if (!form || !settings) return
    setSaving(true)
    setError('')
    setNotice('')
    try {
      const saved = await apiRequest<Settings>('/api/v1/platform/ai-label', { method: 'PUT', body: JSON.stringify({ ...form, row_version: settings.row_version || null }) })
      setSettings(saved)
      setForm(toForm(saved))
      setNotice(t('aiLabel.saved'))
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('aiLabel.saveFailed'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="settings-page">
      <header className="page-header"><div><h1>{t('aiLabel.title')}</h1><p>{t('aiLabel.subtitle')}</p></div></header>
      {error && <p className="form-error" role="alert">{error}</p>}
      {notice && <p className="notice" role="status">{notice}</p>}
      <div className="panel mail-settings">
        <label>{t('aiLabel.textZh')}<input maxLength={40} onChange={(event) => update({ text_zh: event.target.value })} value={form.text_zh} /></label>
        <label>{t('aiLabel.textEn')}<input maxLength={80} onChange={(event) => update({ text_en: event.target.value })} value={form.text_en} /></label>
        <label>{t('aiLabel.position')}
          <select onChange={(event) => update({ position: event.target.value })} value={form.position}>
            {settings.positions.map((position) => <option key={position} value={position}>{t(`aiLabel.positions.${position}`)}</option>)}
          </select>
        </label>
        <label>{t('aiLabel.imPrefix')}<input maxLength={80} onChange={(event) => update({ im_prefix: event.target.value })} value={form.im_prefix} /><small>{t('aiLabel.imPrefixHint')}</small></label>
        <div className="ai-label-preview" aria-label={t('aiLabel.preview')}>
          <strong>{t('aiLabel.preview')}</strong>
          {form.position === 'bubble_corner' && <small>{sample}</small>}
          <div className="ai-label-bubble">{t('aiLabel.sampleReply')}</div>
          {form.position === 'bubble_footer' && <small>{sample}</small>}
        </div>
        <p className="usage-hint">{t('aiLabel.legal')}</p>
        <div className="plans-actions"><button className="primary-button" disabled={!dirty || saving} onClick={() => void save()} type="button">{saving ? t('aiLabel.saving') : t('aiLabel.save')}</button></div>
      </div>
    </section>
  )
}
