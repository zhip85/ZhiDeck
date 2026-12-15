import { CircleHelp } from 'lucide-react'
import { useTranslation } from 'react-i18next'

export function HelpLink({ url }: { url: string }) {
  const { t } = useTranslation()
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
