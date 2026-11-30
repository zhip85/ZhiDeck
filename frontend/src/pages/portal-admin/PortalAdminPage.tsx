import { useState } from 'react'
import { ExternalLink } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { TenantMembership } from '../../types'
import { AnalyticsPanel } from './AnalyticsPanel'
import { CatalogPanel } from './CatalogPanel'
import { MembersPanel } from './MembersPanel'
import { PortalSettingsPanel } from './PortalSettingsPanel'

const TABS = ['settings', 'catalog', 'members', 'analytics'] as const

/** AI portal for administrators: configure the portal, curate resources and apps, manage employees and seats,
 * then review usage. */
export function PortalAdminPage({ tenant }: { tenant: TenantMembership }) {
  const { t } = useTranslation('portal')
  const [tab, setTab] = useState<(typeof TABS)[number]>('settings')

  const heading = tab === 'settings'
    ? { title: t('tabs.settings'), hint: t('tabs.settingsHint') }
    : tab === 'catalog'
      ? { title: t('tabs.catalog'), hint: t('tabs.catalogHint') }
      : { title: t('title'), hint: t('subtitle') }

  return (
    <section className="portal-admin">
      <div className="page-heading">
        <div>
          <span className="eyebrow">{t('eyebrow')}</span>
          <h1>{heading.title}</h1>
          <p>{heading.hint}</p>
        </div>
        <a className="secondary-button" href="/portal" rel="noopener" target="_blank"><ExternalLink size={15} />{t('preview')}</a>
      </div>
      <div className="portal-tabs" role="tablist">
        {TABS.map((key) => (
          <button aria-selected={tab === key} className={tab === key ? 'selected' : ''} key={key} onClick={() => setTab(key)} role="tab" type="button">
            {t(`tabs.${key}`)}
          </button>
        ))}
      </div>
      {tab === 'settings' && <PortalSettingsPanel tenant={tenant} />}
      {tab === 'catalog' && <CatalogPanel tenant={tenant} onManageSeats={() => setTab('members')} />}
      {tab === 'members' && <MembersPanel tenant={tenant} />}
      {tab === 'analytics' && <AnalyticsPanel tenant={tenant} />}
    </section>
  )
}
