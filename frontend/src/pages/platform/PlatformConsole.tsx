import { BuiltinAgentPanel } from '../portal-admin/BuiltinAgentPanel'
import { PortalResourcesPanel } from '../portal-admin/PortalResourcesPanel'
import {
  Building2,
  Boxes,
  Radio,
  Puzzle,
  Package,
  FileText,
  Hexagon,
  PanelLeftClose,
  PanelLeftOpen,
  Layers,
  LayoutDashboard,
  ListRestart,
  Mail,
  BookText,
  ScanEye,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from 'lucide-react'
import { Link, NavLink, useLocation } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { LanguageSwitch } from '../../i18n/LanguageSwitch'
import { AuditLogPage } from '../audit/AuditLogPage'
import { PlatformModelsPage } from './PlatformModelsPage'
import { PlatformOverviewPage } from './PlatformOverviewPage'
import { PlatformTenantsPage } from './PlatformTenantsPage'
import { PlatformJobsPage } from './PlatformJobsPage'
import { PlatformChannelTypesPage } from './PlatformChannelTypesPage'
import { PlatformWidgetTemplatesPage } from './PlatformWidgetTemplatesPage'
import { PlatformMailPage } from './PlatformMailPage'
import { PlatformPlansPage } from './PlatformPlansPage'
import { PlatformSkillsPage } from './PlatformSkillsPage'
import { PlatformGlossaryPage } from './glossary/PlatformGlossaryPage'
import { PlatformAiLabelPage } from './PlatformAiLabelPage'
import { PlatformBaselinePage } from './governance/PlatformBaselinePage'
import { PlatformPiiRulesPage } from './governance/PlatformPiiRulesPage'
import { MarketplacePage } from '../app-marketplace/MarketplacePage'
import { MARKETPLACE } from '../app-marketplace/routes'
import { ProfilePage } from '../account/ProfilePage'
import type { CurrentUser, SidebarCardSettings } from '../../types'
import { useSidebarScroll } from '../../useSidebarScroll'
import { HelpLink } from '../../components/HelpLink'
import { HelpCard } from '../../components/SidebarCards'
import type { PlatformSettingsDraft } from '../platform-settings/types'
import { PlatformSettingsPage } from '../platform-settings/PlatformSettingsPage'
import { ProfileMenu } from '../../components/ProfileMenu'

export function PlatformConsole({
  user,
  onLogout,
  onUserChanged,
  onSidebarCardsSaved,
  settingsDraft,
  onSettingsDraftChanged,
  sidebarCollapsed,
  sidebarSaving,
  sidebarError,
  onToggleSidebar,
}: {
  user: CurrentUser
  onLogout: () => Promise<void>
  onUserChanged: () => Promise<void>
  onSidebarCardsSaved: (cards: SidebarCardSettings) => void
  settingsDraft?: PlatformSettingsDraft
  onSettingsDraftChanged: (draft: PlatformSettingsDraft | undefined) => void
  sidebarCollapsed: boolean
  sidebarSaving: boolean
  sidebarError: string
  onToggleSidebar: () => Promise<void>
}) {
  const { t } = useTranslation('platform')
  const location = useLocation()
  const collapsed = sidebarCollapsed
  const sidebarScroll = useSidebarScroll(location.pathname)
  const isSettingsPage = location.pathname === '/platform/settings'
  const isProfilePage = location.pathname === '/platform/profile'
  const isMarketplace = location.pathname === MARKETPLACE || location.pathname.startsWith(MARKETPLACE + '/')
  const isTenantPage = location.pathname === '/platform/tenants' || location.pathname.startsWith('/platform/tenants/')
  const isAuditPage = location.pathname === '/platform/audit'
  const isModelPage = location.pathname === '/platform/models'
  const isJobsPage = location.pathname === '/platform/jobs'
  const isMailPage = location.pathname === '/platform/mail'
  const isPlansPage = location.pathname === '/platform/plans'
  const isGlossaryPage = location.pathname === '/platform/glossaries'
  const isPiiPage = location.pathname === '/platform/pii-rules'
  const isBaselinePage = location.pathname === '/platform/baseline'
  const isPortalAgentPage = location.pathname === '/platform/portal-agent'
  const isAiLabelPage = location.pathname === '/platform/ai-label'
  const isSkillsPage = location.pathname === '/platform/skills'
  const isChannelTypesPage = location.pathname === '/platform/channel-types'
  const isWidgetTemplatesPage = location.pathname === '/platform/widget-templates'
  const multiTenant = user.deployment?.multi_tenant !== false
  const billing = user.deployment?.billing !== false

  return (
    <div className={`platform-shell${collapsed ? ' sidebar-collapsed' : ''}`}>
      <aside className="platform-sidebar">
        <Link className="brand" to="/platform" aria-label={t('brandHome')}>
          <span className="brand-mark"><Hexagon size={22} strokeWidth={2.2} /><span /></span>
          <span className="brand-word">BeeWork</span>
          <span className="brand-edition">PLATFORM</span>
        </Link>
        <div className="sidebar-scroll" ref={sidebarScroll}>
        <div className="platform-identity" title={t('boundaryBody')}>
          <span className="platform-identity-icon"><ShieldCheck size={18} /></span>
          <span><strong>{t('identityTitle')}</strong><small>{t('identitySub')}</small></span>
        </div>
        <div className="nav-caption">{t('overview')}</div>
        <nav className="primary-nav" aria-label={t('navLabel')}>
          <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} end title={collapsed ? t('overviewPage') : undefined} to="/platform">
            <LayoutDashboard size={18} strokeWidth={1.8} /><span>{t('overviewPage')}</span>
          </NavLink>
        <div className="nav-caption nav-caption-lower">{t('opsData')}</div>
        {multiTenant && <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={collapsed ? t('tenants') : undefined} to="/platform/tenants">
          <Building2 size={18} strokeWidth={1.8} /><span>{t('tenants')}</span>
        </NavLink>}
        <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={collapsed ? t('marketplace.title') : undefined} to={MARKETPLACE}>
          <Package size={18} strokeWidth={1.8} /><span>{t('marketplace.title')}</span>
        </NavLink>
        <div className="nav-caption">{t('definitions')}</div>
        <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={collapsed ? t('sidebarSettings.title') : undefined} to="/platform/settings">
          <Settings size={18} strokeWidth={1.8} /><span>{t('sidebarSettings.title')}</span>
        </NavLink>
        <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={collapsed ? t('models') : undefined} to="/platform/models">
          <Boxes size={18} strokeWidth={1.8} /><span>{t('models')}</span>
        </NavLink>
        {billing && <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={collapsed ? t('plans.nav') : undefined} to="/platform/plans">
          <Layers size={18} strokeWidth={1.8} /><span>{t('plans.nav')}</span>
        </NavLink>}
        <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={collapsed ? t('channelTypes.nav') : undefined} to="/platform/channel-types">
          <Radio size={18} strokeWidth={1.8} /><span>{t('channelTypes.nav')}</span>
        </NavLink>
        <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={collapsed ? t('widgetTemplates') : undefined} to="/platform/widget-templates">
          <Puzzle size={18} strokeWidth={1.8} /><span>{t('widgetTemplates')}</span>
        </NavLink>
        <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={collapsed ? t('glossaries') : undefined} to="/platform/glossaries">
          <BookText size={18} strokeWidth={1.8} /><span>{t('glossaries')}</span>
        </NavLink>
        <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={collapsed ? t('piiRules') : undefined} to="/platform/pii-rules">
          <ScanEye size={18} strokeWidth={1.8} /><span>{t('piiRules')}</span>
        </NavLink>
        <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={collapsed ? t('skills') : undefined} to="/platform/skills">
          <Sparkles size={18} strokeWidth={1.8} /><span>{t('skills')}</span>
        </NavLink>
        <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={collapsed ? t('baseline') : undefined} to="/platform/baseline">
          <ShieldAlert size={18} strokeWidth={1.8} /><span>{t('baseline')}</span>
        </NavLink>
        <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={collapsed ? t('aiLabel.nav') : undefined} to="/platform/ai-label">
          <ScanEye size={18} strokeWidth={1.8} /><span>{t('aiLabel.nav')}</span>
        </NavLink>
        <NavLink className="nav-link" to="/platform/portal-agent"><Sparkles size={18} /><span>{t('portal:builtin.title')}</span></NavLink>
        <div className="nav-caption">{t('opsAudit')}</div>
        <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={collapsed ? t('jobs') : undefined} to="/platform/jobs">
          <ListRestart size={18} strokeWidth={1.8} /><span>{t('jobs')}</span>
        </NavLink>
        <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={collapsed ? t('mail') : undefined} to="/platform/mail">
          <Mail size={18} strokeWidth={1.8} /><span>{t('mail')}</span>
        </NavLink>
        <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={collapsed ? t('auditPage') : undefined} to="/platform/audit">
          <FileText size={18} strokeWidth={1.8} /><span>{t('auditPage')}</span>
        </NavLink>
        </nav>
        <div className="sidebar-spacer" />
        <HelpCard settings={user.sidebar_cards} url={user.help_center_url} />
        </div>
        <div className="sidebar-footer">
        <button
          aria-label={collapsed ? t('expandSidebar') : t('collapseSidebar')}
          className="sidebar-toggle"
          disabled={sidebarSaving}
          onClick={() => void onToggleSidebar()}
          title={collapsed ? t('expandSidebar') : t('collapseSidebar')}
          type="button"
        >
          {collapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
          <span>{t('collapseSidebar')}</span>
        </button>
        {sidebarError && <p className="sidebar-error" role="alert">{t('common:preferenceSaveFailed', { error: sidebarError })}</p>}
        <ProfileMenu name={user.display_name} onLogout={onLogout} profilePath="/platform/profile" role={t('adminRole')} />
        </div>
      </aside>
      <main className="main-area platform-main">
        <header className="topbar">
          <div className="breadcrumbs"><span>{t('breadcrumbRoot')}</span><span className="crumb-slash">/</span><strong>{isSettingsPage ? t('sidebarSettings.title') : isProfilePage ? t('profile') : isMarketplace ? t('marketplace.title') ? t('profile') : isTenantPage ? t('tenants') : isAuditPage ? t('auditPage') : isModelPage ? t('models') : isJobsPage ? t('jobs') : isMailPage ? t('mail') : isPlansPage ? t('plans.nav') : isGlossaryPage ? t('glossaries') : isPiiPage ? t('piiRules') : isBaselinePage ? t('baseline') : isSkillsPage ? t('skills') : isChannelTypesPage ? t('channelTypes.nav') : isWidgetTemplatesPage ? t('widgetTemplates') : isPortalAgentPage ? t('portal:builtin.title') : isAiLabelPage ? t('aiLabel.nav') : t('overviewPage')}</strong></div>
          <div className="topbar-actions">
            <LanguageSwitch persist /><span className="platform-admin-badge"><i />{t('adminBadge')}</span>
            <HelpLink url={user.help_center_url} />
            {user.memberships.length > 0 && <Link className="platform-tenant-link" title={t('boundaryBody')} to="/">{t('enterWorkspace')}</Link>}
          </div>
        </header>
        <div className="page-content platform-content">
          {isSettingsPage
            ? <PlatformSettingsPage onDraftChanged={onSettingsDraftChanged} onSaved={onSidebarCardsSaved} pending={settingsDraft} />
            : isProfilePage
            ? <ProfilePage onChanged={onUserChanged} user={user} />
            : isMarketplace
            ? <MarketplacePage />
            : isAuditPage
            ? <AuditLogPage key="platform-audit" canExport platformMode />
            : isModelPage
              ? <PlatformModelsPage />
              : isPlansPage
                ? (billing ? <PlatformPlansPage /> : <section className="settings-page"><p className="form-error" role="alert">{t('moduleUnavailable')}</p></section>)
              : isGlossaryPage
                ? <PlatformGlossaryPage />
              : isPiiPage
                ? <PlatformPiiRulesPage currentUserId={user.id} />
              : isBaselinePage
                ? <PlatformBaselinePage currentUserId={user.id} />
              : isPortalAgentPage
                ? <><BuiltinAgentPanel /><PortalResourcesPanel /></>
              : isAiLabelPage
                ? <PlatformAiLabelPage />
              : isSkillsPage
                ? <PlatformSkillsPage />
              : isChannelTypesPage
                ? <PlatformChannelTypesPage />
              : isWidgetTemplatesPage
                ? <PlatformWidgetTemplatesPage />
              : isJobsPage
                ? <PlatformJobsPage />
              : isMailPage
                ? <PlatformMailPage />
              : isTenantPage
                ? (multiTenant ? <PlatformTenantsPage currentUserId={user.id} /> : <section className="settings-page"><p className="form-error" role="alert">{t('moduleUnavailable')}</p></section>)
                : <PlatformOverviewPage />}
        </div>
      </main>
    </div>
  )
}
