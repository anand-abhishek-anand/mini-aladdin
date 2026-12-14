import { screen, within } from '@testing-library/react'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../api/client'
import * as reports from '../../api/reports'
import { renderRoute } from '../../test/renderWithProviders'
import type { Dashboard, DashboardPortfolio } from '../../types/api'

vi.mock('../../api/reports')
const getDashboard = vi.mocked(reports.getDashboard)

const CORE: DashboardPortfolio = {
  id: 'p-1',
  name: 'Core India',
  transactions: 3,
  holdings: 2,
  total_value: '483358.00',
  cash: '30000.00',
  net_contributions: '400000.00',
  total_pnl: '83358.00',
  price_date: '2026-12-11',
  benchmark_name: 'NIFTY 50',
  since: '2025-01-01',
  return_since_start: 0.2083,
  benchmark_return: 0.11,
  trend: [400000, 420000, 483358],
  var: {
    amount: '9800.00',
    share: 0.0203,
    confidence: 0.95,
    horizon_days: 1,
    created_at: '2026-12-10T10:00:00Z',
    outdated: true,
  },
  warnings: ['Prices are old: 11 Dec 2026'],
}
const EMPTY: DashboardPortfolio = {
  ...CORE,
  id: 'p-2',
  name: 'Ideas',
  transactions: 0,
  holdings: 0,
  var: null,
  trend: [],
  warnings: [],
}
const DATA: Dashboard = {
  totals: {
    total_value: '483358.00',
    cash: '30000.00',
    net_contributions: '400000.00',
    total_pnl: '83358.00',
    unvalued: [],
  },
  portfolios: [CORE, EMPTY],
}

describe('DashboardPage', () => {
  beforeAll(() => import('./DashboardPage'))
  beforeEach(() => {
    vi.resetAllMocks()
  })

  it('is the first page, with a total and a card for each portfolio', async () => {
    getDashboard.mockResolvedValue(DATA)
    const { router } = renderRoute('/')
    const card = await screen.findByRole('region', { name: 'Core India' })
    expect(router.state.location.pathname).toBe('/dashboard')
    expect(within(card).getByText('₹4,83,358.00')).toBeInTheDocument()
    expect(within(card).getByText('+20.83%')).toBeInTheDocument()
    expect(within(card).getByText('95% 1-day VaR')).toBeInTheDocument()
    expect(within(card).getByText(/before your latest transactions/)).toBeInTheDocument()
    expect(within(card).getByText(/Prices are old/)).toBeInTheDocument()
    expect(within(card).getByRole('link', { name: 'Report' })).toHaveAttribute(
      'href',
      '/portfolios/p-1/report',
    )
    const empty = screen.getByRole('region', { name: 'Ideas' })
    expect(within(empty).getByRole('link', { name: 'Record a deposit' })).toBeInTheDocument()
  })

  it('names the portfolio that blocks the combined value instead of leaving it out', async () => {
    getDashboard.mockResolvedValue({
      totals: { ...DATA.totals, total_value: null, total_pnl: null, unvalued: ['Core India'] },
      portfolios: [{ ...CORE, total_value: null, total_pnl: null }],
    })
    renderRoute('/dashboard')
    expect(await screen.findByRole('note')).toHaveTextContent(
      'No combined value: a holding in Core India has no stored price',
    )
    expect(screen.getByText('Unknown')).toBeInTheDocument()
    expect(screen.getByText('Value unknown')).toBeInTheDocument()
  })

  it('invites a new user to create a portfolio, and reports errors', async () => {
    getDashboard.mockResolvedValueOnce({ ...DATA, portfolios: [] })
    const first = renderRoute('/dashboard')
    expect(await screen.findByRole('link', { name: 'Create your first one' })).toBeInTheDocument()
    first.unmount()
    getDashboard.mockRejectedValue(new ApiError({ message: 'Down', status: 500, code: 'X' }))
    renderRoute('/dashboard')
    expect(await screen.findByRole('alert')).toHaveTextContent('Down')
  })
})
