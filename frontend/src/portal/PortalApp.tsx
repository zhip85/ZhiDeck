import { useCallback, useEffect, useRef, useState } from 'react'
import { ChevronsUpDown, ClipboardCheck, LayoutGrid, ListTodo, PanelRight, Send, LogOut, Menu, MessageSquarePlus, Search, SquareArrowLeft, User, FolderKanban, Sun, X } from 'lucide-react'
import { Link, NavLink, useLocation, useNavigate, useParams, useRoutes } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../api'
import PortalMainConversation from '../pages/portal/PortalMainConversation'
import PortalNoSeat from './PortalNoSeat'
import { LanguageSwitch } from '../i18n/LanguageSwitch'
import type { CurrentUser, TenantMembership } from '../types'
import PortalConversationItem from './PortalConversationItem'
import { PortalSearch } from './PortalSearch'
import { PortalProvider } from './portalContext'
import { portalRouteObjects } from './portalRoutes'
import type { PortalAppEntry, PortalConfig, PortalConversation, PortalProject, PortalResourceEntry, PortalSeat } from './portalTypes'
import './portal.css'

type SplitView = { splitOpen: boolean; onCloseSplit: () => void }

function PortalContent({ config, onLogout, splitOpen, onCloseSplit }: SplitView & { config: PortalConfig; onLogout: () => void }) {
  const location = useLocation()
  return useRoutes(portalRouteObjects(config, onLogout, <PortalMainConversation key={location.key} splitOpen={splitOpen} onCloseSplit={onCloseSplit} />, <ConversationRoute splitOpen={splitOpen} onCloseSplit={onCloseSplit} />))
}

function ConversationRoute(splitView: SplitView) {
  const { conversationId = '' } = useParams()
  return <PortalMainConversation conversationId={conversationId} key={conversationId} {...splitView} />
}

/** Sidebar history is grouped by when it was last used: today / last 7 days / earlier. */
function groupHistory(conversations: PortalConversation[]) {
  const startOfToday = new Date()
  startOfToday.setHours(0, 0, 0, 0)
  const startOfWeek = startOfToday.getTime() - 7 * 24 * 60 * 60 * 1000
  const groups = { today: [] as PortalConversation[], week: [] as PortalConversation[], earlier: [] as PortalConversation[] }
  for (const conversation of [...conversations].sort((a, b) => b.last_active_at.localeCompare(a.last_active_at))) {
    const active = Date.parse(conversation.last_active_at)
    if (active >= startOfToday.getTime()) groups.today.push(conversation)
    else if (active >= startOfWeek) groups.week.push(conversation)
    else groups.earlier.push(conversation)
  }
  return groups
}

/** The employee-side shell. Everything it shows is decided by the server's /portal/me/config. */
export default function PortalApp({ user, tenant, onLogout }: { user: CurrentUser; tenant: TenantMembership; onLogout: () => void }) {
  const { t } = useTranslation('portalApp')
  const [config, setConfig] = useState<PortalConfig | null>(null)
  const [seat, setSeat] = useState<PortalSeat | null>(null)
  const [seatNotice, setSeatNotice] = useState(false)
  const [error, setError] = useState('')
  const [drawer, setDrawer] = useState(false)
  const [split, setSplit] = useState(false)
  const splitButton = useRef<HTMLButtonElement>(null)
  const mobileMenuButton = useRef<HTMLButtonElement>(null)
  const navigate = useNavigate()
  const [menu, setMenu] = useState(false)
  const [searchOpen, setSearchOpen] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [apps, setApps] = useState<PortalAppEntry[]>([])
  const [resources, setResources] = useState<PortalResourceEntry[]>([])
  const [conversations, setConversations] = useState<PortalConversation[]>([])
  const [projects, setProjects] = useState<PortalProject[]>([])
  const [defaultAppId, setDefaultAppId] = useState<string | null>(null)
  const location = useLocation()
  const onConversationRoute = /^\/portal(?:\/c\/[^/]+)?\/?$/.test(location.pathname)
  const splitOpen = onConversationRoute && split
  const menuRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let active = true
    apiRequest<PortalConfig>('/api/v1/portal/me/config', {}, tenant.id)
      .then((result) => { if (active) { setConfig(result); setError('') } })
      .catch((failure: Error) => { if (active) setError(failure.message) })
    return () => { active = false }
  }, [tenant.id, attempt])

  // Entering the portal asks the server whether this member may use it (and records the sign-in / auto-assigns a seat).
  const loadSeat = useCallback(() => {
    apiRequest<PortalSeat>('/api/v1/portal/me/seat', {}, tenant.id)
      .then((result) => { setSeat(result); if (result.auto_assigned) setSeatNotice(true) })
      .catch((failure: Error) => setError(failure.message))
  }, [tenant.id])
  useEffect(() => { loadSeat() }, [loadSeat, attempt])
  // A request waiting for approval is picked up without the employee having to reload.
  useEffect(() => {
    if (seat?.state !== 'requested') return
    const timer = window.setInterval(loadSeat, 20000)
    return () => window.clearInterval(timer)
  }, [seat?.state, loadSeat])

  // The apps, the employee's conversations and projects; reloaded after every change. Only once a seat is held.
  const seatReady = seat?.state === 'assigned'
  const projectsOn = Boolean(config?.nav_projects)
  const reload = useCallback(() => {
    if (!seatReady) return
    apiRequest<PortalAppEntry[]>('/api/v1/portal/me/apps', {}, tenant.id).then(setApps).catch(() => undefined)
    apiRequest<{ items: PortalResourceEntry[] }>('/api/v1/portal/me/agent-resources', {}, tenant.id).then((result) => setResources(result.items)).catch(() => setResources([]))
    apiRequest<{ items: PortalConversation[] }>('/api/v1/portal/me/conversations?limit=100', {}, tenant.id).then((result) => setConversations(result.items)).catch(() => undefined)
    apiRequest<{ default_app_id: string | null }>('/api/v1/portal/me/profile', {}, tenant.id).then((result) => setDefaultAppId(result.default_app_id)).catch(() => undefined)
    if (projectsOn) apiRequest<PortalProject[]>('/api/v1/portal/me/projects', {}, tenant.id).then(setProjects).catch(() => undefined)
  }, [seatReady, projectsOn, tenant.id])
  useEffect(() => { reload() }, [reload])

  function toggleSplit() {
    setSplit(!splitOpen)
    setDrawer(false)
    if (!onConversationRoute) navigate('/portal')
  }

  function closeSplit() {
    setSplit(false)
    const trigger = mobileMenuButton.current?.offsetParent ? mobileMenuButton : splitButton
    trigger.current?.focus()
  }

  async function requestSeat(reason: string) {
    const result = await apiRequest<PortalSeat>('/api/v1/portal/me/seat/request', { method: 'POST', body: JSON.stringify({ reason }) }, tenant.id)
    setSeat(result)
  }

  useEffect(() => { setDrawer(false); setMenu(false) }, [location.key])
  useEffect(() => {
    if (!menu) return
    const close = (event: MouseEvent) => { if (!menuRef.current?.contains(event.target as Node)) setMenu(false) }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [menu])

  if (error) {
    return (
      <main className="portal portal-center">
        <h1>{t('configFailed')}</h1>
        <p role="alert">{error}</p>
        <button className="portal-primary" onClick={() => { setError(''); setAttempt((value) => value + 1) }} type="button">{t('retry')}</button>
      </main>
    )
  }
  if (!config || !seat) return <main className="portal portal-center"><p>{t('loading')}</p></main>
  if (seat.state !== 'assigned') {
    return <PortalNoSeat name={seat.portal_name} onLogout={onLogout} onRefresh={loadSeat} onRequest={requestSeat} requested={seat.state === 'requested'} />
  }

  const name = config.portal_name || t('defaultName')
  const pinned = config.nav_pinned ? conversations.filter((c) => c.pinned) : []
  const history = groupHistory(conversations)
  const groups = [
    ...(config.nav_pinned && pinned.length > 0 ? [{ key: 'pinned', label: t('pinned'), items: pinned }] : []),
    ...(config.nav_recent ? [
      { key: 'today', label: t('home.today'), items: history.today },
      { key: 'week', label: t('home.last7Days'), items: history.week },
      { key: 'earlier', label: t('home.earlier'), items: history.earlier },
    ] : []),
  ]
  const link = ({ isActive }: { isActive: boolean }) => `portal-nav-link${isActive ? ' active' : ''}`

  return (
    <PortalProvider
      key={`${tenant.id}.${user.id}`}
      onSeatLost={loadSeat}
      value={{ tenantId: tenant.id, config, userName: user.display_name, apps, resources, conversations, projects, defaultAppId, reload }}
    >
    <div className="portal portal-shell">
      <header className="portal-mobilebar">
        <button aria-label={t('openMenu')} onClick={() => setDrawer(true)} ref={mobileMenuButton} type="button"><Menu size={20} /></button>
        <strong>{name}</strong>
      </header>
      {drawer && <div className="portal-scrim" onClick={() => setDrawer(false)} />}
      <aside className={`portal-sidebar${drawer ? ' open' : ''}`}>
        <div className="portal-sidebar-head">
          <Link className="portal-brand" to="/portal"><span className="portal-mark"><Sun size={18} strokeWidth={2.2} /></span><strong>{name}</strong></Link>
          <button aria-label={t('closeMenu')} className="portal-drawer-close" onClick={() => setDrawer(false)} type="button"><X size={18} /></button>
        </div>
        <nav aria-label={name} className="portal-nav">
          <NavLink className={({ isActive }) => `portal-nav-link portal-nav-new${isActive ? ' active' : ''}`} end to="/portal"><MessageSquarePlus size={16} />{t('newChat')}</NavLink>
          {config.nav_search && <button aria-controls={searchOpen ? 'portal-sidebar-search' : undefined} aria-expanded={searchOpen} className={`portal-nav-link${searchOpen ? ' active' : ''}`} onClick={() => setSearchOpen((open) => !open)} type="button"><Search size={16} />{t('search')}</button>}
          <NavLink className={link} to="/portal/dispatch"><Send aria-hidden="true" size={16} />{t('main.dispatch')}</NavLink>
          <button aria-controls={splitOpen ? 'portal-side-chat' : undefined} aria-expanded={splitOpen}
            className={`portal-nav-link${splitOpen ? ' active' : ''}`} onClick={toggleSplit} ref={splitButton} type="button">
            <PanelRight aria-hidden="true" size={16} />{t('main.sideChat')}
          </button>
          <NavLink className={link} to="/portal/tasks"><ListTodo aria-hidden="true" size={16} />{t('main.tasks')}</NavLink>
          <NavLink className={link} to="/portal/confirmations"><ClipboardCheck aria-hidden="true" size={16} />{t('main.confirmations')}</NavLink>
          {config.nav_projects && <NavLink className={link} to="/portal/projects"><FolderKanban size={16} />{t('projects')}</NavLink>}
          {config.nav_app_library && <NavLink className={link} to="/portal/apps"><LayoutGrid size={16} />{t('apps')}</NavLink>}
        </nav>
        <div className="portal-history">
          {config.nav_search && searchOpen && <PortalSearch />}
          {groups.every((group) => group.items.length === 0) ? <span>{t('noneYet')}</span> : groups.filter((group) => group.items.length > 0).map((group) => (
            <div className="portal-history-group" key={group.key}>
              <small>{group.label}</small>
              {group.items.map((conversation) => <PortalConversationItem conversation={conversation} key={conversation.id} />)}
            </div>
          ))}
        </div>
        <div className="portal-account" ref={menuRef}>
          {menu && (
            <div className="portal-menu" role="menu">
              <Link role="menuitem" to="/portal/profile"><User size={15} />{t('profile')}</Link>
              {config.has_console && <Link role="menuitem" to="/"><SquareArrowLeft size={15} />{t('backToConsole')}</Link>}
              <button onClick={onLogout} role="menuitem" type="button"><LogOut size={15} />{t('logout')}</button>
            </div>
          )}
          <button aria-expanded={menu} aria-haspopup="menu" aria-label={t('account')} className="portal-account-button" onClick={() => setMenu((value) => !value)} type="button">
            <span className="portal-avatar">{user.display_name.slice(0, 1).toUpperCase()}</span>
            <span className="portal-account-copy"><strong>{user.display_name}</strong><small>{tenant.name}</small></span>
            <ChevronsUpDown size={14} />
          </button>
          <LanguageSwitch persist />
        </div>
      </aside>
      <main className="portal-main">
        {seatNotice && (
          <p className="portal-banner" role="status">
            {t('noSeat.autoAssigned')}
            <button aria-label={t('noSeat.dismiss')} onClick={() => setSeatNotice(false)} type="button"><X size={14} /></button>
          </p>
        )}
        <PortalContent config={config} onLogout={onLogout} splitOpen={splitOpen} onCloseSplit={closeSplit} />
      </main>
    </div>
    </PortalProvider>
  )
}
