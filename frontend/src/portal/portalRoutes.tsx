import type { ReactElement } from 'react'
import { Navigate } from 'react-router-dom'
import type { RouteObject } from 'react-router-dom'
import { DevAutoConsole } from '../pages/portal/DevAutoConsole'
import { PortalDispatch } from '../pages/portal/PortalDispatch'
import { PortalWorkCenter } from '../pages/portal/PortalWorkCenter'
import { PortalLibrary } from './PortalLibrary'
import { PortalProfile } from './PortalProfile'
import { PortalProjectDetail, PortalProjects } from './PortalProjects'
import type { PortalConfig } from './portalTypes'

export function portalRouteObjects(
  config: Pick<PortalConfig, 'nav_projects' | 'nav_app_library'>,
  onLogout: () => void,
  main: ReactElement,
  conversation: ReactElement,
): RouteObject[] {
  const redirectHome = <Navigate replace to="/portal" />
  return [
    { path: '/portal', element: main },
    { path: '/portal/c/:conversationId', element: conversation },
    { path: '/portal/devauto', element: <DevAutoConsole /> },
    { path: '/portal/dispatch', element: <PortalDispatch /> },
    { path: '/portal/tasks', element: <PortalWorkCenter key="tasks" kind="tasks" /> },
    { path: '/portal/confirmations', element: <PortalWorkCenter key="confirmations" kind="confirmations" /> },
    { path: '/portal/search', element: redirectHome },
    { path: '/portal/login', element: redirectHome },
    ...(config.nav_projects ? [
      { path: '/portal/projects', element: <PortalProjects /> },
      { path: '/portal/projects/:projectId', element: <PortalProjectDetail /> },
    ] : []),
    ...(config.nav_app_library ? [{ path: '/portal/apps', element: <PortalLibrary /> }] : []),
    { path: '/portal/profile', element: <PortalProfile onLogout={onLogout} /> },
    { path: '/portal/*', element: redirectHome },
  ]
}
