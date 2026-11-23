import { CircleHelp } from 'lucide-react'
import { useTranslation } from 'react-i18next'

export function HelpLink({ url, card = false }: { url: string; card?: boolean }) {
  const { t } = useTranslation()
  if (card) {
    return (
      <div className="plan-card">
        <div className="plan-icon"><CircleHelp size={16} /></div>
        <strong>{t('helpCardTitle')}</strong>
        {url ? (
          <a className="plan-link" href={url} rel="noopener noreferrer" target="_blank">{t('helpCenter')}</a>
        ) : <span>{t('helpNotConfigured')}</span>}
      </div>
    )
  }
  return url ? (
    <a aria-label={t('help')} className="help-button" href={url} rel="noopener noreferrer" target="_blank">
      <CircleHelp size={17} /><span>{t('help')}</span>
    </a>
  ) : (
    <button aria-label={t('helpNotConfigured')} className="help-button" disabled title={t('helpNotConfigured')} type="button">
      <CircleHelp size={17} /><span>{t('help')}</span>
    </button>
  )
}
