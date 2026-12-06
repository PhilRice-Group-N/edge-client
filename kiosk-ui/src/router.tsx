import { createHashHistory, createRootRoute, createRoute, createRouter, lazyRouteComponent, Navigate, Outlet, redirect } from '@tanstack/react-router'
import { Splash } from '@/screens/Splash'
import { Home } from '@/screens/Home'
import { useKiosk } from '@/store/kiosk'

const needDevice = () => {
  if (!useKiosk.getState().device) throw redirect({ to: '/' })
}

const root = createRootRoute({
  component: Outlet,
  notFoundComponent: () => <Navigate to={useKiosk.getState().device ? '/home' : '/'} replace />,
})

const r = (path: string, component: ReturnType<typeof lazyRouteComponent>, guard = true) =>
  createRoute({ getParentRoute: () => root, path, component, beforeLoad: guard ? needDevice : undefined })

const routeTree = root.addChildren([
  createRoute({ getParentRoute: () => root, path: '/', component: Splash }),
  r(
    '/setup/region',
    lazyRouteComponent(() => import('@/screens/setup/Region'), 'Region'),
    false,
  ),
  r(
    '/setup/claim',
    lazyRouteComponent(() => import('@/screens/setup/Claim'), 'Claim'),
    false,
  ),
  r(
    '/setup/ready',
    lazyRouteComponent(() => import('@/screens/setup/Ready'), 'Ready'),
  ),
  createRoute({ getParentRoute: () => root, path: '/home', component: Home, beforeLoad: needDevice }),
  r(
    '/settings',
    lazyRouteComponent(() => import('@/screens/Settings'), 'Settings'),
  ),
  r(
    '/session/operator',
    lazyRouteComponent(() => import('@/screens/session/Operator'), 'Operator'),
  ),
  r(
    '/session/details',
    lazyRouteComponent(() => import('@/screens/session/Details'), 'Details'),
  ),
  r(
    '/session/$id/capture',
    lazyRouteComponent(() => import('@/screens/session/Capture'), 'Capture'),
  ),
  r(
    '/session/$id/submit',
    lazyRouteComponent(() => import('@/screens/session/Submitting'), 'Submitting'),
  ),
  r(
    '/session/$id/done',
    lazyRouteComponent(() => import('@/screens/session/Done'), 'Done'),
  ),
  r(
    '/training',
    lazyRouteComponent(() => import('@/screens/Training'), 'Training'),
  ),
])

export const router = createRouter({ routeTree, history: createHashHistory(), defaultPreload: false })
