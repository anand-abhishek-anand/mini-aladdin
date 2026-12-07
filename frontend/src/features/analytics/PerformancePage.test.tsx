import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import * as analyticsApi from '../../api/analytics'
import { ApiError } from '../../api/client'
import * as portfolioApi from '../../api/portfolios'
import { renderRoute } from '../../test/renderWithProviders'
import type { Metric, PerformanceReport } from '../../types/api'
import { formatMetric } from './PerformancePage'

vi.mock('../../api/analytics')
vi.mock('../../api/portfolios')
const mocked = vi.mocked(analyticsApi)

const ID = 'p-1'

function metric(key: string, label: string, value: number | null, extra: Partial<Metric> = {}): Metric {
  return {
    key,
    label,
    value,
    kind: 'percent',
    annualised: false,
    unavailable_reason: null,
    description: `${label} description`,
    ...extra,
  }
}

const REPORT: PerformanceReport = {
  portfolio_id: ID,
  price_source: 'yfinance',
  prices_synthetic: false,
  benchmark_code: 'NIFTY50',
  benchmark_name: 'NIFTY 50',
  start: '2024-01-01',
  end: '2024-02-23',
  observations: 40,
  start_value: '0.0000',
  end_value: '107250.0000',
  net_external_flows: '100000.0000',
  investment_gain: '7250.0000',
  metrics: [
    metric('twr', 'Time-weighted return', 0.0725),
    metric('mwrr', 'Money-weighted return (period)', 0.0725),
    metric('cagr', 'CAGR', null, {
      annualised: true,
      unavailable_reason: 'CAGR needs at least one year, but only 53 days available',
    }),
    metric('benchmark_return', 'Benchmark return', 0.031),
    metric('volatility', 'Volatility', 0.2412, { annualised: true }),
    metric('sharpe', 'Sharpe ratio', 1.234, { kind: 'ratio', annualised: true }),
    metric('max_drawdown', 'Maximum drawdown', -0.081),
    metric('beta', 'Beta', 1.5, { kind: 'ratio' }),
  ],
  max_drawdown: { depth: -0.081, peak: '2024-01-10', trough: '2024-01-19', recovered: null },
  series: [
    {
      date: '2024-01-01',
      total_value: '100000.0000',
      cash: '0.0000',
      market_value: '100000.0000',
      net_contributions: '100000.0000',
      external_flow: '100000.0000',
      daily_return: 0,
      log_return: 0,
      cumulative_return: 0,
      benchmark_cumulative_return: null,
      drawdown: 0,
      rolling_volatility: null,
      rolling_sharpe: null,
      is_complete: true,
    },
  ],
  monthly_returns: [
    {
      period: '2024-01',
      start: '2024-01-01',
      end: '2024-01-31',
      portfolio: 0.05,
      benchmark: 0.02,
      observations: 23,
      partial: true,
    },
  ],
  annual_returns: [],
  contributions: [
    { symbol: 'RELIANCE.NS', name: 'Reliance', sector: 'Energy', pnl: '7250.0000', contribution: 0.07 },
  ],
  contribution_residual: 0.0025,
  allocation: {
    as_of: '2024-02-23',
    by_asset_class: [{ label: 'Equity', value: '107250.0000', weight: 1 }],
    by_sector: [{ label: 'Energy', value: '107250.0000', weight: 1 }],
    by_holding: [{ label: 'RELIANCE.NS', value: '107250.0000', weight: 1 }],
  },
  warnings: ['On 2 day(s) at least one holding was marked at an earlier close.'],
  assumptions: {
    risk_free_rate_annual: 0.065,
    periods_per_year: 252,
    min_observations: 20,
    rolling_window: 63,
    max_stale_days: 5,
    calendar: 'NIFTY50 trading days (yfinance)',
    notes: ['Time-weighted return (TWR) chains daily returns.'],
  },
}

describe('PerformancePage', () => {
  beforeAll(async () => {
    await import('./PerformancePage')
  })

  beforeEach(() => {
    vi.resetAllMocks()
    vi.mocked(portfolioApi.getPortfolio).mockResolvedValue({
      id: ID,
      name: 'Core India',
      description: null,
      base_currency: 'INR',
      benchmark_code: 'NIFTY50',
      status: 'ACTIVE',
      inception_date: '2024-01-01',
      created_at: '2026-12-01T00:00:00Z',
      transaction_count: 2,
    })
    mocked.getPerformance.mockResolvedValue(REPORT)
    mocked.getCorrelation.mockRejectedValue(
      new ApiError({
        message: 'Correlation needs at least two open holdings',
        status: 422,
        code: 'TOO_FEW_HOLDINGS',
      }),
    )
  })

  it('shows headline metrics, and says why a metric is missing', async () => {
    renderRoute(`/portfolios/${ID}/performance`)
    const tiles = await screen.findByRole('region', { name: 'Key metrics' })
    const tile = (label: string) => within(tiles).getByText(label).closest('div') as HTMLElement

    expect(tile('Time-weighted return')).toHaveTextContent('+7.25%')
    expect(tile('Volatility')).toHaveTextContent('24.12%') // a spread: no "+" sign
    expect(tile('Sharpe ratio')).toHaveTextContent('1.23')
    expect(tile('Maximum drawdown')).toHaveTextContent('-8.10%')
    expect(tile('CAGR')).toHaveTextContent('—')
    expect(tile('CAGR')).toHaveTextContent('needs at least one year')

    expect(screen.getByText('Gain from investments').nextSibling).toHaveTextContent('₹7,250.00')
    expect(screen.getByRole('note')).toHaveTextContent('earlier close')
    expect(
      await screen.findByText('Correlation needs at least two open holdings'),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '← Core India' })).toHaveAttribute(
      'href',
      `/portfolios/${ID}`,
    )
  })

  it('asks for a new window and a custom risk-free rate', async () => {
    const user = userEvent.setup()
    renderRoute(`/portfolios/${ID}/performance`)
    await screen.findByRole('region', { name: 'Key metrics' })
    expect(mocked.getPerformance).toHaveBeenLastCalledWith(ID, {
      start: undefined,
      riskFreeRate: undefined,
    })

    await user.click(screen.getByRole('button', { name: '1Y' }))
    const call = mocked.getPerformance.mock.lastCall?.[1]
    expect(call?.start).toMatch(/^\d{4}-\d{2}-\d{2}$/)

    await user.type(screen.getByLabelText('Risk-free rate (% p.a.)'), '7')
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    expect(mocked.getPerformance.mock.lastCall?.[1]?.riskFreeRate).toBeCloseTo(0.07, 12)
  })

  it('explains when there is nothing to analyse yet', async () => {
    mocked.getPerformance.mockRejectedValue(
      new ApiError({
        message: 'No stored yfinance prices from 2024-01-01 onwards.',
        status: 422,
        code: 'NO_PRICE_HISTORY',
      }),
    )
    renderRoute(`/portfolios/${ID}/performance`)
    expect(await screen.findByRole('alert')).toHaveTextContent('No stored yfinance prices')
    expect(screen.getByRole('link', { name: /sync prices/ })).toHaveAttribute('href', '/market')
  })
})

describe('formatMetric', () => {
  it('formats percentages, spreads and ratios differently', () => {
    expect(formatMetric({ key: 'twr', kind: 'percent', value: 0.1 })).toBe('+10.00%')
    expect(formatMetric({ key: 'tracking_error', kind: 'percent', value: 0.1 })).toBe('10.00%')
    expect(formatMetric({ key: 'beta', kind: 'ratio', value: 1.2345 })).toBe('1.23')
    expect(formatMetric({ key: 'cagr', kind: 'percent', value: null })).toBe('—')
  })
})
