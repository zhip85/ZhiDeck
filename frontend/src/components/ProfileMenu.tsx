import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { LanguageSwitch } from '../i18n/LanguageSwitch'

export function ProfileMenu({
  name, role, profilePath, onLogout,
}: {
  name: string
  role: string
  profilePath: string
  onLogout: () => Promise<void>
}) {
  const { t } = useTranslation()
  return (
    <details className="profile-menu">
      <summary aria-label={t('accountMenu')} className="profile-button" title={t('accountMenu')}>
        <span className="profile-avatar">{name.slice(0, 2).toUpperCase()}</span>
        <span className="profile-copy"><strong>{name}</strong><small>{role}</small></span>
      </summary>
      <div className="profile-menu-panel">
        <Link to={profilePath} onClick={(event) => event.currentTarget.closest('details')?.removeAttribute('open')}>{t('profileMenu')}</Link>
        <div className="profile-menu-language"><span>{t('language')}</span><LanguageSwitch persist /></div>
        <button onClick={() => void onLogout()} type="button">{t('logout')}</button>
      </div>
    </details>
  )
}
