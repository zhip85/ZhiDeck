import { readPreference, writePreference } from './browserStorage'
import { Fragment, Suspense, lazy, useEffect, useMemo, useRef, useState } from 'react'
import { useSidebarCollapsed } from './useSidebarCollapsed'
import { useSidebarScroll } from './useSidebarScroll'
import {
  Activity,
  MessagesSquare,
  PanelLeftClose,
  PanelLeftOpen,
  ArrowRight,
  BookOpen,
  Bot,
  Boxes,
  ChevronDown,
  ClipboardCheck,
  Command,
  FileText,
  Globe2,
  Hexagon,
  Radio,
  LayoutDashboard,
  Search,
  Settings2,
  ShieldCheck,
  Sparkles,
} from 'lucide-react'
import { Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { apiRequest, hostTenantId, setCurrentEnvironment } from './api'
import { applyLocale, currentLocale, enumLabel, isLocale } from './i18n'
import { LanguageSwitch } from './i18n/LanguageSwitch'
import { resetLanguagePreferenceState } from './i18n/languagePreferenceState'
import { SectionPlaceholder } from './components/SectionPlaceholder'
import { HelpLink } from './components/HelpLink'
import { ProfileMenu } from './components/ProfileMenu'
import { AssistantsPage } from './pages/assistants/AssistantsPage'
import { ChannelsPage } from './pages/channels/ChannelsPage'
import { ApprovalsPage } from './pages/approvals/ApprovalsPage'
import { EnvironmentSwitcher } from './components/EnvironmentSwitcher'
import { NotificationBell } from './components/NotificationBell'
import { NotificationsPage } from './pages/notifications/NotificationsPage'
import { AssistantDetailPage } from './pages/assistants/AssistantDetailPage'
import { VersionsPage } from './pages/assistants/VersionsPage'
import { OrchestrationPage } from './pages/orchestration/OrchestrationPage'
import { ConversationsPage } from './pages/assistants/ConversationsPage'
import { AuditLogPage } from './pages/audit/AuditLogPage'
import { LiveConversationDetailPage } from './pages/conversations/LiveConversationDetailPage'
import { LiveConversationsPage } from './pages/conversations/LiveConversationsPage'
import { AnnotationsPage } from './pages/conversations/AnnotationsPage'
import { EvaluationDetailPage, EvaluationsPage } from './pages/conversations/EvaluationsPage'
import { TracesPage } from './pages/traces/TracesPage'
import { InviteAcceptancePage } from './pages/auth/InviteAcceptancePage'
import { LoginPage } from './pages/auth/LoginPage'
import { Copyright } from './components/Copyright'
import { ForgotPasswordPage, ResetPasswordPage } from './pages/auth/PasswordResetPages'
import { NoTenantAccessPage } from './pages/auth/NoTenantAccessPage'
import { Dashboard } from './pages/dashboard/Dashboard'
import { AssistantPerformanceReport } from './pages/dashboard/AssistantPerformanceReport'
import { ToAApplicationPage } from './pages/app-management/ToAApplicationPage'
import { useToABinding } from './pages/app-management/toaBinding'
import { WorkbenchPage } from './pages/workbench/WorkbenchPage'
import { MembersPage } from './pages/members/MembersPage'
import { PlatformConsole } from './pages/platform/PlatformConsole'
import { ApiFormPage } from './pages/capabilities/ApiFormPage'
import { CapabilitiesPage } from './pages/capabilities/CapabilitiesPage'
import { FlowConnectionFormPage } from './pages/capabilities/FlowConnectionFormPage'
import { McpFormPage } from './pages/capabilities/McpFormPage'
import { SkillFormPage } from './pages/capabilities/SkillFormPage'
import { PortalAdminPage } from './pages/portal-admin/PortalAdminPage'
import { KnowledgeCreatePage } from './pages/knowledge/KnowledgeCreatePage'
import { KnowledgeDetailPage } from './pages/knowledge/KnowledgeDetailPage'
import { KnowledgeListPage } from './pages/knowledge/KnowledgeListPage'
import { ApiKeysPage } from './pages/settings/ApiKeysPage'
import { ProfilePage } from './pages/account/ProfilePage'
import { LoginSecurityPage } from './pages/settings/LoginSecurityPage'
import { NotificationRulesPage } from './pages/settings/NotificationRulesPage'
import { WebhooksPage } from './pages/settings/WebhooksPage'
import { ApprovalPoliciesPage } from './pages/settings/ApprovalPoliciesPage'
import { CustomDomainPage } from './pages/settings/CustomDomainPage'
import { DataPrivacyPage } from './pages/settings/DataPrivacyPage'
import { TenantGlossaryPage } from './pages/settings/TenantGlossaryPage'
import { TenantPiiRulesPage } from './pages/settings/TenantPiiRulesPage'
import { TenantModelSettingsPage } from './pages/settings/TenantModelSettingsPage'
import { UsagePage } from './pages/settings/UsagePage'
import { BillingUsagePage } from './pages/settings/BillingUsagePage'
import { roleLabel } from './roles'
import type { CurrentUser, TenantEnvironmentName } from './types'
import './App.css'
import './design-system.css'

// The employee portal is its own bundle: employees never download the console, and the console never loads portal styles.
const PortalApp = lazy(() => import('./portal/PortalApp'))
const PortalLogin = lazy(() => import('./portal/PortalLogin'))

const navigation = [
  { labelKey: 'dashboard', to: '/', icon: LayoutDashboard, end: true, permission: 'dashboard:view', group: '' },
  { labelKey: 'billing', to: '/billing', icon: FileText, permission: 'billing:view', group: 'run' },
  { labelKey: 'assistants', to: '/assistants', icon: Bot, permission: 'assistants:view', group: 'build' },
  { labelKey: 'knowledge', to: '/knowledge', icon: BookOpen, permission: 'knowledge:view', group: 'build' },
  { labelKey: 'capabilities', to: '/capabilities', icon: Boxes, permission: 'capabilities:view', group: 'build' },
  { labelKey: 'aiPortal', to: '/ai-portal', icon: Globe2, permission: 'portal:view', group: 'run' },
  { labelKey: 'channels', to: '/channels', icon: Radio, permission: 'channels:view', group: 'run' },
  { labelKey: 'toa', to: '/app-management/toa', icon: Hexagon, permission: 'toa:view', group: 'run' },
  { labelKey: 'approvals', to: '/approvals', icon: ClipboardCheck, permission: 'approvals:view', group: 'run' },
]

// Navigation entries with their own page; every other entry still shows the placeholder (listing them here is what
// keeps a placeholder route from shadowing the real one at the same path).
const REAL_PAGES = new Set(['/billing', '/assistants', '/capabilities', '/ai-portal', '/approvals', '/channels', '/knowledge', '/app-management/toa'])

function App() {
  const { t } = useTranslation(['nav', 'common', 'settings', 'notifications', 'channels'])
  const [apiStatus, setApiStatus] = useState<'checking' | 'online' | 'offline'>(
    'checking',
  )
  const [user, setUser] = useState<CurrentUser | null>(null)
  const [sessionLoading, setSessionLoading] = useState(true)
  const [sessionError, setSessionError] = useState('')
  const [activeTenantId, setActiveTenantId] = useState(
    () => readPreference('activeTenant') ?? '',
  )
  const location = useLocation()
  const activeTenant = useMemo(
    () => user?.memberships.find((tenant) => tenant.id === activeTenantId) ?? user?.memberships[0] ?? null,
    [activeTenantId, user],
  )
  const isTenantAdmin = activeTenant?.role === 'tenant_admin'
  const navigate = useNavigate()
  const sidebarPreferenceVersion = useRef(0)
  const [environmentChoice, setEnvironmentChoice] = useState<Record<string, TenantEnvironmentName>>(() => {
    try { return JSON.parse(readPreference('environments') ?? '{}') } catch { return {} }
  })
  // Only an environment the plan offers is ever used; anything stale falls back to production.
  const environment: TenantEnvironmentName =
    activeTenant && environmentChoice[activeTenant.id] && activeTenant.environments.includes(environmentChoice[activeTenant.id])
      ? environmentChoice[activeTenant.id]
      : 'production'
  // Set during render (not in an effect) so child pages' first requests already carry the right header.
  setCurrentEnvironment(activeTenant ? environment : null)
  function handleEnvironmentChange(next: TenantEnvironmentName) {
    if (!activeTenant) return
    const updated = { ...environmentChoice, [activeTenant.id]: next }
    setEnvironmentChoice(updated)
    writePreference('environments', JSON.stringify(updated))
  }
  const { collapsed: sidebarCollapsed, toggle: toggleSidebar, saving: sidebarSaving, error: sidebarError } =
    useSidebarCollapsed(user, (id, value) => {
      sidebarPreferenceVersion.current += 1
      setUser((current) => current?.id === id ? { ...current, sidebar_collapsed: value } : current)
    })
  const sidebarScroll = useSidebarScroll(location.pathname)
  const [pendingApprovals, setPendingApprovals] = useState(0)
  const [approvalsInvolved, setApprovalsInvolved] = useState(false)
  const [approvalsTick, setApprovalsTick] = useState(0)
  const hasPermission = (permission: string) => Boolean(activeTenant?.permissions.includes(permission))
  const canViewSettings = hasPermission('models:view')
  const canEditSettings = hasPermission('models:edit') && activeTenant?.access_mode === 'full'
  const canViewOperations = [
    'conversations:view',
    'handoff:view',
    'annotations:view',
    'evaluations:view',
    'traces:view',
    'approvals:view',
    'audit:view',
  ].some(hasPermission)
  const inAppManagement = location.pathname === '/app-management/toa'
  const toa = useToABinding(hasPermission('toa:view') && !user?.is_platform_admin ? activeTenant?.id : undefined, inAppManagement)
  const visibleNavigation = navigation.filter((item) =>
    (hasPermission(item.permission) || (item.to === '/approvals' && approvalsInvolved))
    && (item.to !== '/app-management/toa' || toa.state.status === 'ready')
    && (item.to !== '/billing' || user?.deployment?.billing !== false),
  )
  const returnPage = visibleNavigation[0]
    ?? (canViewOperations ? { to: '/operations', labelKey: 'operations' } : null)
    ?? (canViewSettings ? { to: '/settings', labelKey: 'settings' } : null)
    ?? (hasPermission('settings:view') ? { to: '/settings/api', labelKey: 'settings' } : null)
    ?? (user?.is_platform_admin ? { to: '/platform', labelKey: 'platform' } : null)
    ?? { to: '/profile', labelKey: 'profile' }
  const deniedPage = <SectionPlaceholder
    denied
    icon={<ShieldCheck size={22} />}
    returnLabel={returnPage.to === '/' ? t('common:backToDashboard') : t('common:goToPage', { page: t(`nav:${returnPage.labelKey}`) })}
    returnTo={returnPage.to}
  />
  const currentPage =
    location.pathname === '/members'
      ? t('nav:members')
      : location.pathname === '/reports/assistant-performance'
      ? t('dashboard:report.title')
      : location.pathname === '/traces'
      ? t('nav:traces')
      : location.pathname.startsWith('/conversations')
      ? t('nav:conversations')
      : location.pathname === '/audit'
      ? t('nav:audit')
      : location.pathname === '/platform/tenants' || location.pathname.startsWith('/platform/tenants/')
      ? t('nav:platformTenants')
      : location.pathname === '/notifications'
      ? t('notifications:title')
      : location.pathname === '/settings/api'
      ? t('channels:keys.title')
      : location.pathname === '/settings/usage'
      ? t('settings:tabs.usage')
      : location.pathname === '/settings/approvals'
      ? t('settings:tabs.approvals')
      : location.pathname === '/settings/privacy'
      ? t('settings:tabs.privacy')
      : location.pathname === '/settings/rules'
      ? t('settings:tabs.rules')
      : location.pathname === '/settings/glossary'
      ? t('settings:tabs.glossary')
      : location.pathname === '/settings/workbench'
      ? t('platform:workbench.title')
      : location.pathname === '/settings/domain'
      ? t('settings:tabs.domain')
      : location.pathname === '/settings'
      ? t('nav:modelSettings')
      : t(`nav:${navigation.find((item) =>
          item.end ? location.pathname === item.to : location.pathname.startsWith(item.to),
        )?.labelKey ?? 'dashboard'}`)

  const canSeeApprovals = Boolean(activeTenant?.permissions.includes('approvals:view')) || approvalsInvolved
  const activeTenantKey = activeTenant?.id
  useEffect(() => {
    // A portal-only member (employee) has no console and no approvals: asking would only earn a 403 on every page.
    if (!user || !activeTenantKey || activeTenant?.role === 'employee') return
    let active = true
    // Approvers are defined by the approval policy, not module permissions (PER-001), so this is not permission-gated.
    const load = () => apiRequest<{ pending_mine: number; visible_count: number }>('/api/v1/approvals/summary', {}, activeTenantKey, true)
      .then((result) => {
        if (!active) return
        setPendingApprovals(result.pending_mine)
        setApprovalsInvolved(result.visible_count > 0)
      })
      .catch(() => active && setPendingApprovals(0))
    void load()
    const timer = window.setInterval(() => void load(), 60000)
    return () => { active = false; window.clearInterval(timer) }
  }, [user, activeTenantKey, activeTenant?.role, approvalsTick])

  useEffect(() => {
    let active = true
    fetch('/health/ready')
      .then((response) => {
        if (!response.ok) throw new Error('API is not ready')
        return response.json()
      })
      .then(() => active && setApiStatus('online'))
      .catch(() => active && setApiStatus('offline'))
    Promise.all([apiRequest<CurrentUser>('/api/v1/auth/me'), hostTenantId()])
      .then(([currentUser, hostTenant]) => {
        if (!active) return
        setUser(currentUser)
        setSessionError('')
        if (isLocale(currentUser.locale) && currentUser.locale !== currentLocale()) {
          void applyLocale(currentUser.locale)
        }
        const storedTenant = readPreference('activeTenant')
        // A white-label host belongs to one tenant: open it, whatever workspace this browser used last (T-124).
        const hostMember = hostTenant && currentUser.memberships.some((item) => item.id === hostTenant) ? hostTenant : ''
        if (hostMember) {
          setActiveTenantId(hostMember)
          writePreference('activeTenant', hostMember)
        } else if (!storedTenant || !currentUser.memberships.some((item) => item.id === storedTenant)) {
          const firstTenant = currentUser.memberships[0]?.id ?? ''
          setActiveTenantId(firstTenant)
          if (firstTenant) writePreference('activeTenant', firstTenant)
        }
      })
      .catch((error: Error) => {
        if (!active) return
        if (error.message !== '请先登录' && error.message !== '登录已过期，请重新登录') {
          setSessionError(error.message)
        }
      })
      .finally(() => active && setSessionLoading(false))
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    const onUnauthorized = () => {
      resetLanguagePreferenceState()
      setUser((current) => {
        if (current) setSessionError(t('common:sessionEnded'))
        return null
      })
    }
    window.addEventListener('beework:unauthorized', onUnauthorized)
    return () => window.removeEventListener('beework:unauthorized', onUnauthorized)
  }, [t])

  /** Step one: a correct password either signs in or, for an account with two-step sign-in, returns a token for step two. */
  async function handleLogin(email: string, password: string): Promise<{ mfaToken: string } | void> {
    const result = await apiRequest<CurrentUser | { mfa_required: true; mfa_token: string }>('/api/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    })
    if ('mfa_required' in result) return { mfaToken: result.mfa_token }
    await finishLogin(result)
  }

  async function handleMfaLogin(mfaToken: string, code: string, recoveryCode: string) {
    const currentUser = await apiRequest<CurrentUser>('/api/v1/auth/login/mfa', {
      method: 'POST',
      body: JSON.stringify({ mfa_token: mfaToken, ...(recoveryCode ? { recovery_code: recoveryCode } : { code }) }),
    })
    await finishLogin(currentUser)
  }

  async function finishLogin(currentUser: CurrentUser) {
    const hostTenant = await hostTenantId()
    resetLanguagePreferenceState()
    setUser(currentUser)
    setSessionError('')
    if (isLocale(currentUser.locale) && currentUser.locale !== currentLocale()) {
      void applyLocale(currentUser.locale)
    }
    const hostMember = hostTenant && currentUser.memberships.some((item) => item.id === hostTenant) ? hostTenant : ''
    const firstTenant = hostMember || (currentUser.memberships[0]?.id ?? '')
    setActiveTenantId(firstTenant)
    if (firstTenant) writePreference('activeTenant', firstTenant)
  }

  async function refreshUser() {
    const preferenceVersion = sidebarPreferenceVersion.current
    const refreshed = await apiRequest<CurrentUser>('/api/v1/auth/me')
    setUser((current) => {
      if (current?.id !== refreshed.id) return current
      return preferenceVersion === sidebarPreferenceVersion.current
        ? refreshed
        : { ...refreshed, sidebar_collapsed: current.sidebar_collapsed }
    })
  }

  async function handleLogout() {
    try {
      await apiRequest<void>('/api/v1/auth/logout', { method: 'POST' })
      resetLanguagePreferenceState()
      setUser(null)
      navigate('/', { replace: true })  // the next person to sign in starts at the home page, not on the page the last one left open
    } catch (error) {
      setSessionError(error instanceof Error ? error.message : t('common:logoutFailed'))
    }
  }

  function handleTenantChange(tenantId: string) {
    setActiveTenantId(tenantId)
    writePreference('activeTenant', tenantId)
    navigate('/')
  }

  if (sessionLoading) {
    return <div className="auth-loading"><span className="brand-mark"><Hexagon size={22} /><span /></span>{t('common:connectingWorkspace')}</div>
  }

  if (!user) {
    if (location.pathname === '/forgot-password') return <ForgotPasswordPage />
    if (location.pathname === '/reset-password') return <ResetPasswordPage />
    if (location.pathname === '/invite') {
      return <InviteAcceptancePage onAccepted={(acceptedUser) => {
        setUser(acceptedUser)
        const firstTenant = acceptedUser.memberships[0]?.id ?? ''
        setActiveTenantId(firstTenant)
        if (firstTenant) writePreference('activeTenant', firstTenant)
      }} />
    }
    if (location.pathname.startsWith('/portal')) {
      return (
        <Suspense fallback={<div className="auth-loading">{t('common:connectingWorkspace')}</div>}>
          <PortalLogin
            error={sessionError}
            onLogin={async (email, password) => {
              const next = await handleLogin(email, password)
              if (!next && location.pathname === '/portal/login') navigate('/portal', { replace: true })
              return next
            }}
            onMfa={async (mfaToken, code, recoveryCode) => {
              await handleMfaLogin(mfaToken, code, recoveryCode)
              if (location.pathname === '/portal/login') navigate('/portal', { replace: true })
            }}
          />
        </Suspense>
      )
    }
    return <LoginPage onLogin={handleLogin} onMfa={handleMfaLogin} error={sessionError} />
  }

  if (user.restriction) {
    // Two-step enrolment or an expired password has to be dealt with first (T-093): nothing else is reachable until then.
    return (
      <div className="restricted-shell">
        <header className="restricted-bar"><span className="brand-word">ZhiDeck</span><button className="secondary-button" onClick={handleLogout} type="button">{t('common:logout')}</button></header>
        <ProfilePage onChanged={refreshUser} user={user} />
      </div>
    )
  }

  if (!user.is_platform_admin && !user.memberships.length) {
    return <NoTenantAccessPage user={user} onLogout={handleLogout} />
  }

  const inPortal = location.pathname === '/portal' || location.pathname.startsWith('/portal/')
  if (inPortal && activeTenant) {
    return (
      <Suspense fallback={<div className="auth-loading">{t('common:connectingWorkspace')}</div>}>
        <PortalApp key={activeTenant.id} onLogout={handleLogout} tenant={activeTenant} user={user} />
      </Suspense>
    )
  }
  // A portal-only employee has no console: send them to the portal wherever they land.
  if (activeTenant?.role === 'employee' && !user.is_platform_admin) {
    return <Navigate to="/portal" replace />
  }

  if (user.is_platform_admin && !user.memberships.length && !location.pathname.startsWith('/platform')) {
    return <Navigate to="/platform" replace />
  }

  if (user.is_platform_admin && location.pathname.startsWith('/platform')) {
    return <PlatformConsole user={user} onLogout={handleLogout} onUserChanged={refreshUser} sidebarCollapsed={sidebarCollapsed} sidebarSaving={sidebarSaving} sidebarError={sidebarError} onToggleSidebar={toggleSidebar} />
  }

  return (
    <div className={`app-shell${sidebarCollapsed ? ' sidebar-collapsed' : ''}${inAppManagement ? ' toa-console' : ''}`}>
      <aside className="sidebar">
        <Link className="brand" to="/" aria-label={t('nav:brandHome')}>
          <span className="brand-mark">
            <Hexagon size={22} strokeWidth={2.2} />
            <span />
          </span>
          <span className="brand-word">ZhiDeck</span>
          <span className="brand-edition">TAP</span>
        </Link>

        <div className="sidebar-scroll" ref={sidebarScroll}>
        <label className="workspace-switch">
          <span className="workspace-avatar">{activeTenant?.name.slice(0, 1) ?? 'A'}</span>
          <span className="workspace-copy">
            <strong>{activeTenant?.name ?? t('nav:noTenant')}</strong>
            <small>{activeTenant ? enumLabel('plan', activeTenant.plan) : t('nav:contactPlatformAdmin')}</small>
          </span>
          {user.memberships.length > 1 ? (
            <select
              aria-label={t('nav:switchWorkspace')}
              value={activeTenant?.id ?? ''}
              onChange={(event) => handleTenantChange(event.target.value)}
            >
              {user.memberships.map((tenant) => <option key={tenant.id} value={tenant.id}>{tenant.name}</option>)}
            </select>
          ) : <ChevronDown size={15} />}
        </label>

        <div className="nav-caption">{t('nav:workspace')}</div>
        <nav className="primary-nav" aria-label={t('nav:mainNav')}>
          {visibleNavigation.map(({ labelKey, to, icon: Icon, end, group }, index, visible) => (
            <Fragment key={to}>
            {group && visible[index - 1]?.group !== group && <div className="nav-group-caption">{t(`nav:group.${group}`)}</div>}
            <NavLink
              className={({ isActive }) => `nav-link${isActive || (to === '/' && location.pathname === '/reports/assistant-performance') ? ' active' : ''}`}
              end={end}
              title={sidebarCollapsed ? t(`nav:${labelKey}`) : undefined}
              to={to}
            >
              <Icon size={18} strokeWidth={1.8} />
              <span>{t(`nav:${labelKey}`)}</span>
              {to === '/approvals' && pendingApprovals > 0 && <b className="nav-badge" aria-label={t('nav:pendingApprovals', { count: pendingApprovals })}>{pendingApprovals}</b>}
            </NavLink>
            </Fragment>
          ))}
        <div className="nav-caption nav-caption-lower">{t('nav:manage')}</div>
        {canViewOperations && (
          <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={sidebarCollapsed ? t('nav:operations') : undefined} to="/operations">
            <Activity size={18} strokeWidth={1.8} />
            <span>{t('nav:operations')}</span>
          </NavLink>
        )}
        {canViewSettings && (
          <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={sidebarCollapsed ? t('nav:settings') : undefined} to="/settings">
            <Settings2 size={18} strokeWidth={1.8} />
            <span>{t('nav:settings')}</span>
          </NavLink>
        )}
        {hasPermission('conversations:view') && (
          <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={sidebarCollapsed ? t('nav:conversations') : undefined} to="/conversations">
            <MessagesSquare size={18} strokeWidth={1.8} />
            <span>{t('nav:conversations')}</span>
          </NavLink>
        )}
        {hasPermission('annotations:view') && (
          <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={sidebarCollapsed ? t('nav:annotations') : undefined} to="/annotations">
            <ClipboardCheck size={18} strokeWidth={1.8} />
            <span>{t('nav:annotations')}</span>
          </NavLink>
        )}
        {hasPermission('evaluations:view') && (
          <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={sidebarCollapsed ? t('nav:evaluations') : undefined} to="/evaluations">
            <ClipboardCheck size={18} strokeWidth={1.8} />
            <span>{t('nav:evaluations')}</span>
          </NavLink>
        )}
        {hasPermission('traces:view') && (
          <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={sidebarCollapsed ? t('nav:traces') : undefined} to="/traces">
            <Activity size={18} strokeWidth={1.8} />
            <span>{t('nav:traces')}</span>
          </NavLink>
        )}
        {hasPermission('audit:view') && (
          <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={sidebarCollapsed ? t('nav:audit') : undefined} to="/audit">
            <FileText size={18} strokeWidth={1.8} />
            <span>{t('nav:audit')}</span>
          </NavLink>
        )}
        {(isTenantAdmin || hasPermission('devices:view')) && (
          <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={sidebarCollapsed ? t('platform:workbench.title') : undefined} to="/settings/workbench">
            <ShieldCheck size={18} strokeWidth={1.8} />
            <span>{t('platform:workbench.title')}</span>
          </NavLink>
        )}
        {isTenantAdmin && (
          <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={sidebarCollapsed ? t('nav:members') : undefined} to="/members">
            <ShieldCheck size={18} strokeWidth={1.8} />
            <span>{t('nav:members')}</span>
          </NavLink>
        )}
        {user.is_platform_admin && (
          <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} title={sidebarCollapsed ? t('nav:platform') : undefined} to="/platform">
            <Boxes size={18} strokeWidth={1.8} />
            <span>{t('nav:platform')}</span>
          </NavLink>
        )}
        </nav>

        <div className="sidebar-spacer" />
        {hasPermission('capabilities:view') && <div className="plan-card">
          <div className="plan-icon"><Sparkles size={16} /></div>
          <strong>{t('nav:planTitle')}</strong>
          <span>{t('nav:planBody')}</span>
          <Link className="plan-link" to="/capabilities">{t('nav:viewCapabilities')} <ArrowRight size={14} /></Link>
        </div>}
        <HelpLink card url={user.help_center_url} />
        </div>
        <div className="sidebar-footer">
        <button
          aria-label={sidebarCollapsed ? t('nav:expandSidebar') : t('nav:collapseSidebar')}
          className="sidebar-toggle"
          disabled={sidebarSaving}
          onClick={() => void toggleSidebar()}
          title={sidebarCollapsed ? t('nav:expandSidebar') : t('nav:collapseSidebar')}
          type="button"
        >
          {sidebarCollapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
          <span>{t('nav:collapseSidebar')}</span>
        </button>
        {sidebarError && <p className="sidebar-error" role="alert">{t('common:preferenceSaveFailed', { error: sidebarError })}</p>}
        <ProfileMenu name={user.display_name} onLogout={handleLogout} profilePath="/profile" role={roleLabel(activeTenant?.role ?? '', activeTenant?.custom_role_name)} />
        <Copyright className="sidebar-copyright" />
        </div>
      </aside>

      <main className={location.pathname === '/settings/workbench' ? 'main-area workbench-console' : 'main-area'}>
        <header className="topbar">
          <div className="breadcrumbs">
            <span>{activeTenant?.name ?? 'ZhiDeck'}</span><span className="crumb-slash">/</span><strong>{currentPage}</strong>
          </div>
          <div className="topbar-actions">
            {activeTenant && <EnvironmentSwitcher onChange={handleEnvironmentChange} tenantId={activeTenant.id} value={environment} />}
            <LanguageSwitch persist />
            <button className="search-button" type="button" aria-label={t('common:search')}>
              <Search size={16} /><span>{t('common:searchAnything')}</span><kbd><Command size={11} /> K</kbd>
            </button>
            <span className={`service-status ${apiStatus}`} title={`API ${apiStatus}`}>
              <i />{apiStatus === 'online' ? t('common:apiOnline') : apiStatus === 'offline' ? t('common:apiOffline') : t('common:apiChecking')}
            </span>
            {activeTenant && <NotificationBell key={activeTenant.id} tenantId={activeTenant.id} />}
            <HelpLink url={user.help_center_url} />
          </div>
        </header>
        <div className="page-content">
          {activeTenant?.access_mode === 'read_only' && (
            <p className="tenant-readonly-banner" role="status">
              {t('nav:readonlyBanner', { status: enumLabel('tenantStatus', activeTenant.tenant_status) })}
            </p>
          )}
          <Routes key={`${activeTenant?.id ?? ''}:${environment}`}>
            <Route path="/" element={hasPermission('dashboard:view') ? <Dashboard environment={environment} user={user} tenant={activeTenant} /> : hasPermission('billing:view') ? <Navigate to="/billing" replace /> : deniedPage} />
            <Route path="/reports/assistant-performance" element={hasPermission('dashboard:view') && activeTenant ? <AssistantPerformanceReport environment={environment} key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/assistants" element={hasPermission('assistants:view') && activeTenant ? <AssistantsPage key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            {navigation.slice(1).filter((item) => !REAL_PAGES.has(item.to)).map(({ labelKey, to, icon: Icon, permission }) => (
              <Route key={to} path={to} element={hasPermission(permission) ? <SectionPlaceholder title={t(`nav:${labelKey}`)} icon={<Icon size={22} />} /> : deniedPage} />
            ))}
            <Route path="/operations" element={canViewOperations ? <SectionPlaceholder title={t('nav:operations')} icon={<Activity size={22} />} /> : deniedPage} />
            <Route path="/capabilities" element={hasPermission('capabilities:view') && activeTenant ? <CapabilitiesPage key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/capabilities/skill/new" element={hasPermission('capabilities:edit') && activeTenant && activeTenant.access_mode === 'full' ? <SkillFormPage key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/capabilities/skill/:capabilityId" element={hasPermission('capabilities:view') && activeTenant ? <SkillFormPage key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/capabilities/mcp/new" element={hasPermission('capabilities:edit') && activeTenant && activeTenant.access_mode === 'full' ? <McpFormPage deployment={user?.deployment} key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/capabilities/mcp/:capabilityId" element={hasPermission('capabilities:view') && activeTenant ? <McpFormPage deployment={user?.deployment} key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/capabilities/api/new" element={hasPermission('capabilities:edit') && activeTenant && activeTenant.access_mode === 'full' ? <ApiFormPage key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/capabilities/api/:capabilityId" element={hasPermission('capabilities:view') && activeTenant ? <ApiFormPage key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/capabilities/chatflow/new" element={hasPermission('capabilities:edit') && activeTenant && activeTenant.access_mode === 'full' ? <FlowConnectionFormPage key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/capabilities/chatflow/:connectionId" element={hasPermission('capabilities:view') && activeTenant ? <FlowConnectionFormPage key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/capabilities/workflow/new" element={hasPermission('capabilities:edit') && activeTenant && activeTenant.access_mode === 'full' ? <FlowConnectionFormPage key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/capabilities/workflow/:connectionId" element={hasPermission('capabilities:view') && activeTenant ? <FlowConnectionFormPage key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/app-management" element={<Navigate to="/app-management/toa" replace />} />
            <Route path="/app-management/toa" element={
              toa.state.status === 'unavailable' ? deniedPage :
              toa.state.status === 'loading' ? <p role="status">{t('settings:toa.loading')}</p> :
              toa.state.status === 'error' ? <section className="panel">
                <p className="form-error" role="alert">{toa.state.message}</p>
                <button className="secondary-button" type="button" onClick={toa.retry}>{t('settings:toa.reload')}</button>
              </section> :
              activeTenant && <ToAApplicationPage key={activeTenant.id} tenantId={activeTenant.id} binding={toa.state.binding}
                editable={hasPermission('toa:edit') && activeTenant.access_mode === 'full'} onSaved={toa.saved} />
            } />
            <Route path="/ai-portal" element={hasPermission('portal:view') && activeTenant ? <PortalAdminPage key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/knowledge" element={hasPermission('knowledge:view') && activeTenant ? <KnowledgeListPage key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/knowledge/new" element={hasPermission('knowledge:edit') && activeTenant && activeTenant.access_mode === 'full' ? <KnowledgeCreatePage key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/knowledge/:kbId" element={hasPermission('knowledge:view') && activeTenant ? <KnowledgeDetailPage key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/traces" element={hasPermission('traces:view') && activeTenant ? <TracesPage key={activeTenant.id} tenantId={activeTenant.id} /> : deniedPage} />
            <Route path="/conversations" element={hasPermission('conversations:view') && activeTenant ? <LiveConversationsPage environment={environment} key={activeTenant.id} tenantId={activeTenant.id} /> : deniedPage} />
            <Route path="/conversations/:id" element={hasPermission('conversations:view') && activeTenant ? <LiveConversationDetailPage key={activeTenant.id} tenantId={activeTenant.id} /> : deniedPage} />
            <Route path="/annotations" element={hasPermission('annotations:view') && activeTenant ? <AnnotationsPage key={activeTenant.id} tenantId={activeTenant.id} canEdit={hasPermission('annotations:edit')} canDelete={hasPermission('annotations:delete')} /> : deniedPage} />
            <Route path="/evaluations" element={hasPermission('evaluations:view') && activeTenant ? <EvaluationsPage key={activeTenant.id} tenantId={activeTenant.id} canEdit={hasPermission('evaluations:edit')} /> : deniedPage} />
            <Route path="/evaluations/:evaluationId" element={hasPermission('evaluations:view') && activeTenant ? <EvaluationDetailPage key={activeTenant.id} tenantId={activeTenant.id} canEdit={hasPermission('evaluations:edit')} /> : deniedPage} />
            <Route path="/audit" element={hasPermission('audit:view') && activeTenant ? <AuditLogPage key={activeTenant.id} tenantId={activeTenant.id} canExport={hasPermission('audit:export')} /> : deniedPage} />
            <Route path="/notifications" element={activeTenant ? <NotificationsPage key={activeTenant.id} tenantId={activeTenant.id} /> : deniedPage} />
            <Route path="/channels" element={hasPermission('channels:view') && activeTenant ? <ChannelsPage key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/settings/api" element={hasPermission('settings:view') && activeTenant ? <ApiKeysPage key={activeTenant.id} tenantId={activeTenant.id} canEdit={hasPermission('settings:edit') && activeTenant.access_mode === 'full'} environments={activeTenant.environments} /> : deniedPage} />
            <Route path="/settings/webhooks" element={hasPermission('settings:view') && activeTenant ? <WebhooksPage key={activeTenant.id} tenantId={activeTenant.id} canEdit={hasPermission('settings:edit') && activeTenant.access_mode === 'full'} /> : deniedPage} />
            <Route path="/settings/security" element={hasPermission('settings:view') && activeTenant ? <LoginSecurityPage key={activeTenant.id} tenantId={activeTenant.id} canEdit={hasPermission('settings:edit') && activeTenant.access_mode === 'full'} /> : deniedPage} />
            <Route path="/profile" element={<ProfilePage user={user} onChanged={refreshUser} />} />
            <Route path="/settings/notifications" element={hasPermission('settings:view') && activeTenant ? <NotificationRulesPage key={activeTenant.id} tenantId={activeTenant.id} canEdit={hasPermission('settings:edit') && activeTenant.access_mode === 'full'} /> : deniedPage} />
            <Route path="/approvals" element={canSeeApprovals && activeTenant ? <ApprovalsPage key={activeTenant.id} onChanged={() => setApprovalsTick((value) => value + 1)} tenant={activeTenant} /> : deniedPage} />
            <Route path="/settings/usage" element={hasPermission('settings:view') && activeTenant ? <UsagePage key={activeTenant.id} tenantId={activeTenant.id} canEdit={hasPermission('settings:edit') && activeTenant.access_mode === 'full'} /> : deniedPage} />
            <Route path="/billing" element={hasPermission('billing:view') && activeTenant ? <BillingUsagePage key={activeTenant.id} tenantId={activeTenant.id} /> : deniedPage} />
            <Route path="/settings/approvals" element={hasPermission('settings:view') && activeTenant ? <ApprovalPoliciesPage key={activeTenant.id} tenantId={activeTenant.id} canEdit={isTenantAdmin && activeTenant.access_mode === 'full'} /> : deniedPage} />
            <Route path="/settings/glossary" element={hasPermission('settings:view') && activeTenant ? <TenantGlossaryPage key={activeTenant.id} tenantId={activeTenant.id} canDelete={hasPermission('settings:delete') && activeTenant.access_mode === 'full'} canEdit={hasPermission('settings:edit') && activeTenant.access_mode === 'full'} /> : deniedPage} />
            <Route path="/settings/rules" element={hasPermission('settings:view') && activeTenant ? <TenantPiiRulesPage key={activeTenant.id} tenantId={activeTenant.id} canDelete={hasPermission('settings:delete') && activeTenant.access_mode === 'full'} canEdit={hasPermission('settings:edit') && activeTenant.access_mode === 'full'} /> : deniedPage} />
            <Route path="/settings/privacy" element={hasPermission('settings:view') && activeTenant ? <DataPrivacyPage key={activeTenant.id} tenantId={activeTenant.id} canEdit={hasPermission('settings:edit') && activeTenant.access_mode === 'full'} /> : deniedPage} />
            <Route path="/settings/workbench" element={activeTenant && (isTenantAdmin || hasPermission('devices:view')) ? <WorkbenchPage key={activeTenant.id} tenantId={activeTenant.id} canViewLicense={hasPermission('devices:view')} canManagePolicy={isTenantAdmin} editable={activeTenant.access_mode === 'full'} /> : deniedPage} />
            <Route path="/settings/domain" element={hasPermission('settings:view') && activeTenant ? <CustomDomainPage key={activeTenant.id} canEdit={activeTenant.role === 'tenant_admin' && activeTenant.access_mode === 'full'} tenantId={activeTenant.id} /> : deniedPage} />
            <Route path="/assistants/:assistantId" element={hasPermission('assistants:view') && activeTenant ? <AssistantDetailPage environment={environment} key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/assistants/:assistantId/oc" element={hasPermission('orchestration:view') && activeTenant ? <OrchestrationPage key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/assistants/:assistantId/oc/:stage" element={hasPermission('orchestration:view') && activeTenant ? <OrchestrationPage key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/assistants/:assistantId/versions" element={hasPermission('assistants:view') && activeTenant ? <VersionsPage key={activeTenant.id} tenant={activeTenant} /> : deniedPage} />
            <Route path="/assistants/:assistantId/conversations" element={hasPermission('conversations:view') && activeTenant ? <ConversationsPage key={activeTenant.id} tenantId={activeTenant.id} /> : deniedPage} />
            <Route path="/settings" element={canViewSettings && activeTenant ? <TenantModelSettingsPage key={activeTenant.id} tenantId={activeTenant.id} canEdit={canEditSettings} defaultEnvironment={environment} /> : deniedPage} />
            <Route path="/members" element={isTenantAdmin && activeTenant ? <MembersPage key={activeTenant.id} tenant={activeTenant} currentUserId={user.id} onMembershipChanged={refreshUser} /> : deniedPage} />
            <Route path="/platform/*" element={<Navigate to="/" replace />} />
            <Route path="*" element={<SectionPlaceholder title={t('nav:dashboard')} icon={<LayoutDashboard size={22} />} />} />
          </Routes>
        </div>
      </main>
    </div>
  )
}

export default App
