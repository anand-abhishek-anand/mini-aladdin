import { createBrowserRouter, Navigate, type RouteObject } from 'react-router'

import { LoginPage, RegisterPage } from './auth/AuthPages'
import { RequireAuth } from './auth/RequireAuth'
import { SystemStatusPage } from './features/system/SystemStatusPage'
import { AppLayout } from './layouts/AppLayout'
import { NotFoundPage } from './pages/NotFoundPage'

// Lazy: the charting library is only downloaded when someone opens market data.
const loadMarketPage = async () => ({
  Component: (await import('./features/market/MarketDataPage')).MarketDataPage,
})
const loadPortfolios = async () => ({
  Component: (await import('./features/portfolio/PortfoliosPage')).PortfoliosPage,
})
const loadPortfolio = async () => ({
  Component: (await import('./features/portfolio/PortfolioPage')).PortfolioPage,
})
const loadPerformance = async () => ({
  Component: (await import('./features/analytics/PerformancePage')).PerformancePage,
})
const loadPredictions = async () => ({
  Component: (await import('./features/ml/PredictionsPage')).PredictionsPage,
})
const loadRisk = async () => ({
  Component: (await import('./features/risk/RiskPage')).RiskPage,
})
const loadOptimization = async () => ({
  Component: (await import('./features/optimization/OptimizationPage')).OptimizationPage,
})
const loadAssistant = async () => ({
  Component: (await import('./features/assistant/AssistantPage')).AssistantLayout,
})
const loadAsk = async () => ({
  Component: (await import('./features/assistant/AssistantPage')).AskPage,
})
const loadDocuments = async () => ({
  Component: (await import('./features/assistant/DocumentsPage')).DocumentsPage,
})
const loadConnect = async () => ({
  Component: (await import('./features/assistant/ConnectPage')).ConnectPage,
})

const loadDashboard = async () => ({
  Component: (await import('./features/dashboard/DashboardPage')).DashboardPage,
})
const loadSettings = async () => ({
  Component: (await import('./features/settings/SettingsPage')).SettingsPage,
})
const loadReport = async () => ({
  Component: (await import('./features/report/ReportPage')).ReportPage,
})

export const routes: RouteObject[] = [
  {
    path: '/',
    element: <AppLayout />,
    children: [
      // Public
      { index: true, element: <Navigate to="/dashboard" replace /> }, // or login, if signed out
      { path: 'status', element: <SystemStatusPage /> },
      { path: 'login', element: <LoginPage /> },
      { path: 'register', element: <RegisterPage /> },
      // Signed-in only
      {
        element: <RequireAuth />,
        children: [
          { path: 'dashboard', lazy: loadDashboard },
          { path: 'settings', lazy: loadSettings },
          { path: 'market', lazy: loadMarketPage },
          { path: 'market/:symbol', lazy: loadMarketPage },
          { path: 'portfolios', lazy: loadPortfolios },
          { path: 'portfolios/:portfolioId', lazy: loadPortfolio },
          { path: 'portfolios/:portfolioId/performance', lazy: loadPerformance },
          { path: 'portfolios/:portfolioId/risk', lazy: loadRisk },
          { path: 'portfolios/:portfolioId/optimization', lazy: loadOptimization },
          { path: 'portfolios/:portfolioId/report', lazy: loadReport },
          { path: 'predictions', lazy: loadPredictions },
          {
            path: 'assistant',
            lazy: loadAssistant,
            children: [
              { index: true, lazy: loadAsk },
              { path: 'documents', lazy: loadDocuments },
              { path: 'connect', lazy: loadConnect },
            ],
          },
        ],
      },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
]

export const router = createBrowserRouter(routes)
