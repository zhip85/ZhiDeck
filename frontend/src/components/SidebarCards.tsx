import { ArrowRight, CircleHelp, Sparkles } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import type { SidebarCardSettings } from '../types'
import './sidebar-cards.css'

export function PromotionCard({ settings }: { settings?: SidebarCardSettings }) {
  const { t } = useTranslation('nav')
  if (settings?.promotion_enabled === false) return null
  const url = settings?.promotion_url ?? '/capabilities'
  const label = <>{settings?.promotion_link_text || t('viewCapabilities')} <ArrowRight size={14} /></>
  return (
    <div className="plan-card sidebar-configurable-card">
      <div className="plan-icon"><Sparkles size={16} /></div>
      <strong>{settings?.promotion_title || t('planTitle')}</strong>
      <span>{settings?.promotion_body || t('planBody')}</span>
      {url.startsWith('/') ? <Link className="plan-link" to={url}>{label}</Link>
        : url && <a className="plan-link" href={url} rel="noopener noreferrer" target="_blank">{label}</a>}
    </div>
  )
}

export function HelpCard({ url, settings }: { url: string; settings?: SidebarCardSettings }) {
  const { t } = useTranslation()
  if (settings?.help_enabled === false) return null
  return (
    <div className="plan-card sidebar-configurable-card">
      <div className="plan-icon"><CircleHelp size={16} /></div>
      <strong>{settings?.help_title || t('helpCardTitle')}</strong>
      {settings?.help_body && <span>{settings.help_body}</span>}
      {url ? (
        <a className="plan-link" href={url} rel="noopener noreferrer" target="_blank">{settings?.help_link_text || t('helpCenter')}</a>
      ) : <span>{t('helpNotConfigured')}</span>}
    </div>
  )
}
