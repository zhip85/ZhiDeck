import { useEffect, useId, useState } from 'react'
import type { FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiRequestError, apiRequest } from '../../api'
import type { SidebarCardSettings } from '../../types'
import type { PlatformSettings, PlatformSettingsDraft } from './types'
import './platform-settings.css'

const endpoint = '/api/v1/platform/settings'
const fields = {
  promotion: {
    enabled: 'promotion_enabled', title: 'promotion_title', body: 'promotion_body',
    linkText: 'promotion_link_text', url: 'promotion_url',
  },
  help: {
    enabled: 'help_enabled', title: 'help_title', body: 'help_body',
    linkText: 'help_link_text', url: 'help_center_url',
  },
} as const

function CardFields({ kind, values, onChange }: {
  kind: 'promotion' | 'help'
  values: SidebarCardSettings
  onChange: (patch: Partial<SidebarCardSettings>) => void
}) {
  const { t } = useTranslation('platform')
  const urlHint = useId()
  const keys = fields[kind]
  return (
    <fieldset className="panel platform-settings-fields">
      <legend>{t(`sidebarSettings.${kind}`)}</legend>
      <label className="platform-settings-toggle">
        <input name={keys.enabled} checked={values[keys.enabled]} onChange={(event) => onChange({ [keys.enabled]: event.target.checked })} type="checkbox" />
        {t(`sidebarSettings.${kind}Enabled`)}
      </label>
      <label>{t('sidebarSettings.cardTitle')}
        <input name={keys.title} maxLength={80} value={values[keys.title]} onChange={(event) => onChange({ [keys.title]: event.target.value })} />
      </label>
      <label>{t('sidebarSettings.cardBody')}
        <textarea name={keys.body} maxLength={240} rows={3} value={values[keys.body]} onChange={(event) => onChange({ [keys.body]: event.target.value })} />
      </label>
      <label>{t('sidebarSettings.linkText')}
        <input name={keys.linkText} maxLength={80} value={values[keys.linkText]} onChange={(event) => onChange({ [keys.linkText]: event.target.value })} />
      </label>
      <label>{t(`sidebarSettings.${kind}Url`)}
        <input
          aria-describedby={urlHint}
          autoCapitalize="none"
          inputMode="url"
          name={keys.url}
          maxLength={2048}
          onChange={(event) => onChange({ [keys.url]: event.target.value })}
          spellCheck={false}
          type={kind === 'help' ? 'url' : 'text'}
          value={values[keys.url]}
        />
        <small id={urlHint}>{t(`sidebarSettings.${kind}UrlHint`)}</small>
      </label>
    </fieldset>
  )
}

export function PlatformSettingsPage({ pending, onDraftChanged, onSaved }: {
  pending: PlatformSettingsDraft | undefined
  onDraftChanged: (draft: PlatformSettingsDraft | undefined) => void
  onSaved: (cards: SidebarCardSettings) => void
}) {
  const { t } = useTranslation('platform')
  const [settings, setSettings] = useState<PlatformSettings | undefined>(pending?.base)
  const [needsLoad, setNeedsLoad] = useState(!pending)
  const [attempt, setAttempt] = useState(0)
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<Error>()
  const draft = pending?.cards ?? settings?.sidebar_cards
  const dirty = Boolean(pending)
  const conflict = error instanceof ApiRequestError && error.status === 409

  useEffect(() => {
    if (!needsLoad) return
    const controller = new AbortController()
    apiRequest<PlatformSettings>(endpoint, { signal: controller.signal }).then((result) => {
      setSettings(result)
      setNeedsLoad(false)
    }).catch((failure: Error) => {
      if (!controller.signal.aborted) setError(failure)
    })
    return () => controller.abort()
  }, [attempt, needsLoad])

  function update(patch: Partial<SidebarCardSettings>) {
    if (!settings || !draft) return
    const cards = { ...draft, ...patch }
    onDraftChanged(JSON.stringify(cards) === JSON.stringify(settings.sidebar_cards) ? undefined : { base: settings, cards })
    setSaved(false)
  }

  function reload() {
    setError(undefined)
    setSettings(undefined)
    onDraftChanged(undefined)
    setNeedsLoad(true)
    setAttempt((value) => value + 1)
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    if (!draft || !settings || !dirty || saving || conflict) return
    setSaving(true)
    setError(undefined)
    try {
      const result = await apiRequest<PlatformSettings>(endpoint, {
        method: 'PUT',
        body: JSON.stringify({ row_version: settings.row_version, sidebar_cards: draft }),
      })
      setSettings(result)
      onDraftChanged(undefined)
      onSaved(result.sidebar_cards)
      setSaved(true)
    } catch (failure) {
      setError(failure instanceof Error ? failure : new Error(t('sidebarSettings.saveFailed')))
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="settings-page">
      <header className="page-header">
        <div><h1>{t('sidebarSettings.title')}</h1><p>{t('sidebarSettings.subtitle')}</p></div>
      </header>
      {error && <div className="form-error" role="alert">
        <p>{conflict ? t('sidebarSettings.conflict') : error.message}</p>
        {(conflict || !settings) && <button className="secondary-button" onClick={reload} type="button">
          {conflict ? t('sidebarSettings.discardAndReload') : t('assistants:retry')}
        </button>}
      </div>}
      {!draft && !error && <p role="status">{t('sidebarSettings.loading')}</p>}
      {draft && <form className="platform-settings-form" onSubmit={(event) => void save(event)}>
        <fieldset className="platform-settings-form" disabled={saving}>
          <CardFields kind="promotion" values={draft} onChange={update} />
          <CardFields kind="help" values={draft} onChange={update} />
        </fieldset>
        <div className="platform-settings-actions">
          <button className="primary-button" disabled={saving || !dirty || conflict} type="submit">
            {t(saving ? 'sidebarSettings.saving' : 'sidebarSettings.save')}
          </button>
          <span role="status">{t(saved ? 'sidebarSettings.saved' : dirty ? 'sidebarSettings.unsaved' : 'sidebarSettings.upToDate')}</span>
        </div>
      </form>}
    </section>
  )
}
