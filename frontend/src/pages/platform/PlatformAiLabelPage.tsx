import { ScanEye, MessageSquareText, ShieldCheck, Save } from 'lucide-react'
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

  if (!form || !settings) return <section className="settings-page">{error ? <p role="alert">{error} <button className="text-button" type="button" onClick={() => void load()}>{t('assistants:retry')}</button></p> : <p role="status">{t('aiLabel.loading')}</p>}</section>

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
    <section className="settings-page platform-ai-label">
      <header className="page-header ai-settings-heading"><div className="ai-settings-title"><span className="ai-settings-icon"><ScanEye size={24} /></span><div><h1>{t('aiLabel.title')}</h1><p>{t('aiLabel.subtitle')}</p></div></div></header>
      {error && <p className="form-error" role="alert">{error}</p>}
      {notice && <p className="notice" role="status">{notice}</p>}
      <div className="ai-label-layout"><div className="panel ai-settings-card ai-label-form">
        <div className="ai-settings-card-heading"><h2>{t('aiLabel.appearance')}</h2><p>{t('aiLabel.appearanceHint')}</p></div>
        <label>{t('aiLabel.textZh')}<input maxLength={40} onChange={(event) => update({ text_zh: event.target.value })} value={form.text_zh} /></label>
        <label>{t('aiLabel.textEn')}<input maxLength={80} onChange={(event) => update({ text_en: event.target.value })} value={form.text_en} /></label>
        <label>{t('aiLabel.position')}
          <select onChange={(event) => update({ position: event.target.value })} value={form.position}>
            {settings.positions.map((position) => <option key={position} value={position}>{t(`aiLabel.positions.${position}`)}</option>)}
          </select>
        </label>
        <label>{t('aiLabel.imPrefix')}<input maxLength={80} onChange={(event) => update({ im_prefix: event.target.value })} value={form.im_prefix} /><small>{t('aiLabel.imPrefixHint')}</small></label>

        <div className="ai-settings-actions"><span className="ai-settings-save-status">{t(dirty ? 'aiLabel.unsaved' : 'aiLabel.upToDate')}</span><button className="primary-button" disabled={!dirty || saving} onClick={() => void save()} type="button"><Save size={16} />{saving ? t('aiLabel.saving') : t('aiLabel.save')}</button></div>
      </div><aside className="ai-label-preview-column">
        <section className="panel ai-settings-card"><div className="ai-settings-card-heading"><h2><MessageSquareText size={18} />{t('aiLabel.preview')}</h2><p>{t('aiLabel.previewHint')}</p></div>
          <div className="ai-label-chat-stage"><div className="ai-label-chat-avatar"><ScanEye size={18} /></div><div className="ai-label-chat-message">
            <div className="ai-label-chat-bubble">{form.position === 'bubble_corner' && <span className="ai-label-chat-badge">{sample}</span>}<p>{t('aiLabel.sampleReply')}</p>{form.position === 'bubble_footer' && <span className="ai-label-chat-footer">{sample}</span>}</div>
          </div></div>
          <div className="ai-label-im-preview"><span>{t('aiLabel.imPreview')}</span><p><strong>{form.im_prefix}</strong> {t('aiLabel.sampleReply')}</p></div>
        </section>
        <div className="ai-label-compliance"><ShieldCheck size={20} /><p>{t('aiLabel.legal')}</p></div>
      </aside></div>
    </section>
  )
}
