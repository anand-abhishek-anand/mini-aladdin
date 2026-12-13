import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../api/client'
import * as api from '../../api/optimization'
import * as portfolioApi from '../../api/portfolios'
import { renderRoute } from '../../test/renderWithProviders'
import type { OptimizationReport, OptimizedPortfolio } from '../../types/api'
import { suggestedCap } from './OptimizationPage'

vi.mock('../../api/optimization')
vi.mock('../../api/portfolios')
const mocked = vi.mocked(api)

const ID = 'p-1'
const PATH = `/portfolios/${ID}/optimization`

function portfolio(method: string, label: string, weights: [number, number]): OptimizedPortfolio {
  return {
    method,
    label,
    description: `${label} description.`,
    available: true,
    reason: null,
    adjusted: method === 'RISK_PARITY',
    expected_return: 0.13,
    volatility: 0.15,
    sharpe: 0.43,
    effective_holdings: 1.9,
    turnover: Math.abs(weights[0] - 0.7),
    traded_amount: '40000.00',
    cost_amount: '60.00',
    positions: [
      {
        symbol: 'RELIANCE.NS',
        weight: weights[0],
        change: weights[0] - 0.7,
        trade_amount: String(((weights[0] - 0.7) * 100000).toFixed(2)),
        risk_share: 0.6,
      },
      {
        symbol: 'ITC.NS',
        weight: weights[1],
        change: weights[1] - 0.3,
        trade_amount: String(((weights[1] - 0.3) * 100000).toFixed(2)),
        risk_share: 0.4,
      },
    ],
  }
}

const strategy = (method: string, label: string, sharpe: number) => ({
  method,
  label,
  annual_return: 0.12,
  volatility: 0.16,
  sharpe,
  sharpe_error: 0.58,
  max_drawdown: -0.14,
  average_turnover: 0.08,
  total_cost: 0.004,
  promised_return: 0.21,
  promised_volatility: 0.14,
  relaxed_turnover: method === 'MIN_VARIANCE' ? 2 : 0,
  fallbacks: 0,
})

const REPORT: OptimizationReport = {
  portfolio_id: ID,
  run_group: 'run-1',
  created_at: '2026-12-13T12:00:00Z',
  price_source: 'yfinance',
  prices_synthetic: false,
  as_of: '2026-12-11',
  invested_value: '100000.00',
  cash: '5000.00',
  request: {
    symbols: [],
    max_weight: 0.6,
    min_weight: 0,
    max_sector: null,
    max_turnover: 0.3,
    cost_rate: 0.0015,
    window_days: 504,
  },
  risk_free_rate: 0.065,
  data_start: '2024-12-02',
  data_end: '2026-12-11',
  observations: 504,
  mean_shrinkage: 0.82,
  covariance_shrinkage: 0.05,
  assets: [
    {
      symbol: 'RELIANCE.NS',
      name: 'Reliance',
      sector: 'Energy',
      held: true,
      current_weight: 0.7,
      expected_return: 0.12,
      sample_return: 0.2,
      return_error: 0.17,
      volatility: 0.24,
    },
    {
      symbol: 'ITC.NS',
      name: 'ITC',
      sector: 'FMCG',
      held: true,
      current_weight: 0.3,
      expected_return: 0.11,
      sample_return: 0.02,
      return_error: 0.14,
      volatility: 0.2,
    },
  ],
  current: { ...portfolio('CURRENT', "Today's weights", [0.7, 0.3]), cost_amount: '0.00' },
  portfolios: [
    portfolio('EQUAL_WEIGHT', 'Equal weight', [0.5, 0.5]),
    portfolio('MIN_VARIANCE', 'Minimum variance', [0.4, 0.6]),
    portfolio('RISK_PARITY', 'Risk parity', [0.45, 0.55]),
    {
      method: 'MAX_SHARPE',
      label: 'Maximum Sharpe',
      description: '',
      available: false,
      reason: 'No allowed portfolio is expected to beat the risk-free rate (6.5%).',
      adjusted: false,
      expected_return: null,
      volatility: null,
      sharpe: null,
      effective_holdings: null,
      turnover: null,
      traded_amount: null,
      cost_amount: null,
      positions: [],
    },
  ],
  frontier: [
    { volatility: 0.15, expected_return: 0.115 },
    { volatility: 0.24, expected_return: 0.12 },
  ],
  backtest: {
    available: true,
    reason: null,
    start: '2025-01-01',
    end: '2026-12-11',
    days: 480,
    rebalances: 8,
    rebalance_days: 63,
    strategies: [
      strategy('EQUAL_WEIGHT', 'Equal weight', 0.5),
      strategy('MIN_VARIANCE', 'Minimum variance', 0.61),
    ],
    curve_dates: ['2025-01-01', '2026-12-11'],
    curves: { EQUAL_WEIGHT: [1, 1.2], MIN_VARIANCE: [1, 1.25] },
  },
  warnings: ['Only 504 days of common history.'],
  assumptions: ['Long-only.'],
  limitations: ['Not advice.'],
}

describe('OptimizationPage', () => {
  beforeAll(async () => {
    await import('./OptimizationPage')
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
      transaction_count: 3,
    })
    mocked.getUniverse.mockResolvedValue({
      as_of: '2026-12-11',
      invested_value: '100000.00',
      cash: '5000.00',
      holdings: [
        {
          symbol: 'RELIANCE.NS',
          name: 'Reliance',
          sector: 'Energy',
          weight: 0.7,
          market_value: '70000.00',
        },
        { symbol: 'ITC.NS', name: 'ITC', sector: 'FMCG', weight: 0.3, market_value: '30000.00' },
      ],
      candidates: [
        { symbol: 'TCS.NS', name: 'Tata Consultancy Services', sector: 'IT' },
        { symbol: 'HDFCBANK.NS', name: 'HDFC Bank', sector: 'Banks' },
      ],
    })
    mocked.getLatestOptimization.mockResolvedValue(REPORT)
    mocked.listOptimizationRuns.mockResolvedValue([
      { run_group: 'run-1', created_at: REPORT.created_at, stocks: 2, headline: '2 stocks: A' },
      { run_group: 'run-0', created_at: REPORT.created_at, stocks: 2, headline: '2 stocks: B' },
    ])
  })

  it('compares weightings, explains a missing one and shows promised against delivered', async () => {
    renderRoute(PATH)
    const table = await screen.findByRole('table', { name: /Weightings compared/ })
    expect(table).toHaveTextContent('Minimum variance description.')
    expect(
      screen.getByText('Limits: at most 60% per stock, turnover up to 30%, trading cost 0.15%.'),
    ).toBeInTheDocument()
    expect(table).toHaveTextContent('No allowed portfolio is expected to beat')
    expect(table).toHaveTextContent('Adjusted to fit your limits.')

    const test = screen.getByRole('table', { name: /Walk-forward results/ })
    const row = within(test).getByText('Minimum variance').closest('tr')
    expect(row).toHaveTextContent('12.0%21.0%16.0%14.0%0.61 ± 0.58-14.0%8.0%0.40%')
    expect(screen.getByText(/in 2 of 8 quarters, price moves had/)).toBeInTheDocument()
    expect(screen.getByRole('note')).toHaveTextContent('Only 504 days')
    expect(screen.getByRole('table', { name: /Estimated return/ })).toHaveTextContent('± 17.0%')
  })

  it('shows the weights of the chosen method', async () => {
    renderRoute(PATH)
    const table = await screen.findByRole('table', { name: /Minimum variance weights/ })
    expect(within(table).getAllByRole('row')[1]).toHaveTextContent('ITC.NS')
    expect(table).toHaveTextContent('−30.0%')
    await userEvent.click(screen.getByRole('button', { name: 'Equal weight' }))
    expect(screen.getByRole('table', { name: /Equal weight weights/ })).toHaveTextContent('−20.0%')
    expect(screen.queryByRole('button', { name: 'Maximum Sharpe' })).not.toBeInTheDocument()
  })

  it('sends picks and limits as fractions, leaving blank limits out', async () => {
    mocked.getLatestOptimization.mockRejectedValue(
      new ApiError({ code: 'NO_OPTIMIZATION', message: 'none', status: 404 }),
    )
    mocked.runOptimization.mockResolvedValue(REPORT)
    renderRoute(PATH)
    expect(await screen.findByText(/No comparison yet/)).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Search stocks'), 'tata')
    await userEvent.click(screen.getByRole('checkbox', { name: /TCS.NS/ }))
    expect(screen.getByLabelText(/Most per stock/)).toHaveValue(50) // 3 stocks: suggested cap
    await userEvent.type(screen.getByLabelText(/Turnover limit/), '20')
    await userEvent.click(screen.getByRole('button', { name: 'Compare weightings' }))
    expect(mocked.runOptimization).toHaveBeenCalledWith(ID, {
      symbols: ['TCS.NS'],
      max_weight: 0.5,
      min_weight: 0,
      max_sector: null,
      max_turnover: 0.2,
      cost_rate: 0.0015,
      window_days: 504,
    })
    expect(await screen.findByRole('table', { name: /Weightings compared/ })).toBeInTheDocument()
  })

  it('shows why impossible limits failed and can open an earlier run', async () => {
    mocked.runOptimization.mockRejectedValue(
      new ApiError({
        code: 'INFEASIBLE_LIMITS',
        message: '2 stocks capped at 30% each can hold at most 60% of the money, not 100%.',
        status: 422,
      }),
    )
    mocked.getOptimizationRun.mockResolvedValue({ ...REPORT, run_group: 'run-0' })
    renderRoute(PATH)
    await userEvent.click(await screen.findByRole('button', { name: 'Compare weightings' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('at most 60%')
    await userEvent.click(screen.getByRole('button', { name: 'Open' }))
    expect(mocked.getOptimizationRun).toHaveBeenCalledWith(ID, 'run-0')
  })

  it('suggests a cap that is always possible', () => {
    for (let n = 1; n <= 50; n += 1) expect((suggestedCap(n) / 100) * n).toBeGreaterThanOrEqual(1)
    expect(suggestedCap(10)).toBe(15)
  })
})
