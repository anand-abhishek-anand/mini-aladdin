import { createBrowserRouter, type RouteObject } from 'react-router'

import { SystemStatusPage } from './features/system/SystemStatusPage'
import { AppLayout } from './layouts/AppLayout'
import { NotFoundPage } from './pages/NotFoundPage'

const loadMarketPage = async () => ({
  Component: (await import('./features/market/MarketDataPage')).MarketDataPage,
})

export const routes: RouteObject[] = [
  {
    path: '/',
    element: <AppLayout />,
    children: [
      { index: true, element: <SystemStatusPage /> },
      // Lazy: the charting library is only downloaded when someone opens market data.
      { path: 'market', lazy: loadMarketPage },
      { path: 'market/:symbol', lazy: loadMarketPage },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
]

export const router = createBrowserRouter(routes)
