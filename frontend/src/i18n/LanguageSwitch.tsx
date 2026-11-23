import { useSyncExternalStore } from 'react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../api'
import { applyLocale, currentLocale } from './index'
import {
  beginLanguagePreferenceRequest,
  failLanguagePreferenceRequest,
  finishLanguagePreferenceRequest,
  getLanguagePreferenceSnapshot,
  subscribeToLanguagePreferenceState,
} from './languagePreferenceState'
import type { Locale } from './index'

/** EN / 中 toggle. When `persist` is set the choice is also saved to the user profile. */
export function LanguageSwitch({ persist = false }: { persist?: boolean }) {
  const { t } = useTranslation()
  const active = currentLocale()
  const preferenceState = useSyncExternalStore(subscribeToLanguagePreferenceState, getLanguagePreferenceSnapshot)

  async function choose(locale: Locale) {
    if (locale === active && (!persist || !preferenceState.error)) return
    const generation = beginLanguagePreferenceRequest()
    if (generation === null) return
    try {
      if (locale !== active) await applyLocale(locale)
      if (!persist) return
      await apiRequest('/api/v1/auth/me/preferences', {
        method: 'PATCH',
        body: JSON.stringify({ locale }),
      })
    } catch (failure) {
      failLanguagePreferenceRequest(generation, failure instanceof Error ? failure.message : t('requestFailed'))
    } finally {
      finishLanguagePreferenceRequest(generation)
    }
  }

  return (
    <div>
      <div aria-label={t('switchLanguage')} className="language-switch" role="group">
        {([['en', 'EN'], ['zh-CN', '中']] as [Locale, string][]).map(([locale, label]) => (
          <button
            aria-pressed={active === locale}
            className={active === locale ? 'selected' : ''}
            disabled={preferenceState.saving}
            key={locale}
            onClick={() => void choose(locale)}
            type="button"
          >{label}</button>
        ))}
      </div>
      {preferenceState.error && <span role="alert">{t('preferenceSaveFailed', { error: preferenceState.error })}</span>}
    </div>
  )
}
