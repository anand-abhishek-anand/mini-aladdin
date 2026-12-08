import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../api/client'
import * as portfolioApi from '../../api/portfolios'
import * as riskApi from '../../api/risk'
import { renderRoute } from '../../test/renderWithProviders'
import type {
  MethodResult,
  RiskReport,
  ScenarioLibrary,
  StressReport,
  VaREstimate,
} from '../../types/api'
import { levelLabel } from './RiskPage'

vi.mock('../../api/risk')
vi.mock('../../api/portfolios')
const mocked = vi.mocked(riskApi)

const ID = 'p-1'

function estimate(confidence: number, scale: number): VaREstimate {
  const varLoss = 0.01 * scale
  return {
    confidence,
    var: varLoss,
    var_amount: (200000 * varLoss).toFixed(2),
    cvar: varLoss * 1.3,
    cvar_amount: (200000 * varLoss * 1.3).toFixed(2),
    tail_count: 5,
    sampling_band_amount: null,
    statement: `Historical: with ${levelLabel(confidence)} confidence ... VaR is not the maximum possible loss.`,
  }
}

function method(name: MethodResult['method'], factor: number): MethodResult {
  return {
    run_id: `run-${name}`,
    method: name,
    model: `${name} model`,
    observations: 119,
    estimates: [
      estimate(0.9, 1 * factor),
      estimate(0.95, 1.4 * factor),
      estimate(0.99, 2 * factor),
    ],
    worst_loss_in_sample: name === 'parametric' ? null : 0.045,
    distribution:
      name === 'parametric'
        ? []
        : [
            { start: -0.05, end: -0.02, count: 4 },
            { start: -0.02, end: 0.01, count: 80 },
            { start: 0.01, end: 0.04, count: 35 },
          ],
    parameters: {},
    assumptions: [`${name} assumption`],
    limitations: [`${name} limitation`],
  }
}

const REPORT: RiskReport = {
  portfolio_id: ID,
  run_group: 'group-1',
  created_at: '2026-12-08T10:00:00Z',
  price_source: 'yfinance',
  prices_synthetic: false,
  as_of: '2024-06-14',
  total_value: '200000.00',
  cash: '30000.00',
  invested_value: '170000.00',
  data_start: '2024-01-02',
  data_end: '2024-06-14',
  observations: 119,
  horizon_days: 1,
  lookback_days: 365,
  confidence_levels: [0.9, 0.95, 0.99],
  methods: [method('historical', 1), method('parametric', 0.9), method('monte_carlo', 0.95)],
  decomposition: {
    run_id: 'run-d',
    confidence: 0.95,
    volatility: 0.21,
    daily_sigma: 0.0132,
    diversification_ratio: 1.12,
    diversified_var_amount: '4300.00',
    undiversified_var_amount: '4800.00',
    average_correlation: 0.41,
    assets: [
      {
        instrument_id: 1,
        symbol: 'RELIANCE.NS',
        name: 'Reliance Industries',
        sector: 'Oil Gas & Consumable Fuels',
        market_value: '100000.00',
        weight: 0.5,
        volatility: 0.24,
        beta: 1.5,
        marginal_contribution: 0.017,
        risk_share: 0.68,
        component_var_amount: '2924.00',
        standalone_var_amount: '3100.00',
        observations: 119,
      },
    ],
    concentration: {
      hhi: 0.55,
      effective_holdings: 1.8,
      top_holding_weight: 0.59,
      top_five_weight: 1,
      sector_weights: { 'Oil Gas & Consumable Fuels': 0.59, 'Information Technology': 0.41 },
      sector_hhi: 0.52,
      flags: ['RELIANCE.NS is 58.8% of the invested value (flag above 20%)'],
    },
    downside: {
      semi_deviation: 0.14,
      worst_day: -0.041,
      worst_day_date: '2024-03-13',
      worst_window: -0.041,
      worst_window_end: '2024-03-13',
      share_of_down_days: 0.46,
    },
    assumptions: ['Euler split'],
    limitations: ['Illustrative thresholds'],
  },
  warnings: [],
  notes: ['VaR is a threshold, not the maximum loss.'],
}

const LIBRARY: ScenarioLibrary = {
  scenarios: [
    {
      key: 'market_down_10',
      name: 'Market -10%',
      description: 'NIFTY 50 falls 10%.',
      kind: 'price',
      market_shock: -0.1,
      sector_shocks: {},
      symbol_shocks: {},
      beta_scaled: true,
      illustrative: false,
    },
    {
      key: 'volatility_x2',
      name: 'Volatility doubles',
      description: 'Every volatility doubles.',
      kind: 'risk_model',
      market_shock: null,
      sector_shocks: {},
      symbol_shocks: {},
      beta_scaled: true,
      illustrative: false,
    },
  ],
  sectors: ['Oil Gas & Consumable Fuels'],
  symbols: ['RELIANCE.NS'],
  all_sectors: ['Information Technology', 'Oil Gas & Consumable Fuels'],
}

const STRESS: StressReport = {
  run_id: 'stress-1',
  portfolio_id: ID,
  created_at: '2026-12-08T10:05:00Z',
  price_source: 'yfinance',
  prices_synthetic: false,
  as_of: '2024-06-14',
  total_value: '200000.00',
  cash: '30000.00',
  results: [
    {
      scenario: { ...LIBRARY.scenarios[0]! },
      total_value_before: '200000.00',
      pnl: '-15000.00',
      pnl_pct: -0.075,
      total_value_after: '185000.00',
      lines: [
        {
          symbol: 'RELIANCE.NS',
          sector: 'Oil Gas & Consumable Fuels',
          value_before: '100000.00',
          shock: -0.15,
          rule: 'market x beta',
          pnl: '-15000.00',
          value_after: '85000.00',
        },
      ],
      notes: [],
    },
  ],
  risk_model_stresses: [
    {
      key: 'volatility_x2',
      name: 'Volatility doubles',
      description: 'Every volatility doubles.',
      confidence: 0.95,
      horizon_days: 1,
      base_var_amount: '4300.00',
      stressed_var_amount: '8600.00',
      change_pct: 1,
    },
  ],
  unavailable: [],
  warnings: [],
  assumptions: ['Instant moves'],
  limitations: ['No probability'],
}

describe('RiskPage', () => {
  beforeAll(async () => {
    await import('./RiskPage')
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
    mocked.getLatestVar.mockRejectedValue(
      new ApiError({
        message: 'No VaR run for this portfolio yet',
        status: 404,
        code: 'NO_RISK_RUN',
      }),
    )
    mocked.getScenarios.mockResolvedValue(LIBRARY)
    mocked.listRiskRuns.mockResolvedValue([])
    mocked.runVar.mockResolvedValue(REPORT)
    mocked.runStress.mockResolvedValue(STRESS)
  })

  it('runs VaR with the chosen settings and shows every model with its caveats', async () => {
    const user = userEvent.setup()
    renderRoute(`/portfolios/${ID}/risk`)
    expect(await screen.findByText(/No risk analysis yet/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '10 days' }))
    await user.click(screen.getByRole('button', { name: 'Student-t (fat tails)' }))
    await user.type(screen.getByLabelText('Seed (optional)'), '42')
    await user.click(screen.getByRole('button', { name: 'Run VaR analysis' }))

    expect(mocked.runVar).toHaveBeenCalledWith(ID, {
      confidence_levels: [0.9, 0.95, 0.99],
      horizon_days: 10,
      lookback_days: 365,
      distribution: 'student_t',
      simulations: 10000,
      seed: 42,
    })

    const table = await screen.findByRole('region', { name: 'VaR and CVaR by model' })
    const historical = within(table).getByRole('row', { name: /Historical simulation/ })
    expect(historical).toHaveTextContent('₹2,800.00') // 95%: 1.4% of 2 L
    expect(historical).toHaveTextContent('₹3,640.00') // its CVaR
    expect(screen.getByText(/not the maximum possible loss/)).toBeInTheDocument()
    expect(screen.getByText('monte_carlo limitation')).toBeInTheDocument()
    expect(screen.getByText('parametric assumption')).toBeInTheDocument()
    expect(screen.getByText(/RELIANCE.NS is 58.8%/)).toBeInTheDocument()
    expect(screen.getByLabelText('Distribution of 1-day portfolio returns')).toBeInTheDocument()
    expect(
      screen.getByText(/It is the worst seen here, not the worst possible/),
    ).toBeInTheDocument()
  })

  it('names the holdings without enough history and links to market data', async () => {
    const user = userEvent.setup()
    mocked.runVar.mockRejectedValue(
      new ApiError({
        message: 'Too short: RELIANCE.NS (29), TCS.NS (29).',
        status: 422,
        code: 'INSUFFICIENT_HISTORY',
      }),
    )
    renderRoute(`/portfolios/${ID}/risk`)
    await user.click(await screen.findByRole('button', { name: 'Run VaR analysis' }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('RELIANCE.NS (29)')
    expect(within(alert).getByRole('link', { name: /sync prices/ })).toHaveAttribute(
      'href',
      '/market',
    )
  })

  it('runs the chosen stress scenarios plus a custom one', async () => {
    const user = userEvent.setup()
    mocked.getLatestVar.mockResolvedValue(REPORT)
    renderRoute(`/portfolios/${ID}/risk`)
    const form = await screen.findByRole('form', { name: 'Stress scenarios' })

    await user.click(within(form).getByRole('checkbox', { name: /Volatility doubles/ }))
    await user.click(within(form).getByRole('checkbox', { name: 'Custom scenario' }))
    await user.type(within(form).getByLabelText('Market move (%)'), '-12')
    await user.click(within(form).getAllByRole('button', { name: '+ Add' })[1]!)
    await user.type(within(form).getByLabelText('Single-stock shocks: shock in percent'), '-30')
    await user.click(within(form).getByRole('button', { name: 'Run stress tests' }))

    expect(mocked.runStress).toHaveBeenCalledWith(ID, {
      scenario_keys: ['market_down_10'],
      custom: [
        {
          name: 'My scenario',
          market_shock: -0.12,
          beta_scaled: true,
          sector_shocks: {},
          symbol_shocks: { 'RELIANCE.NS': -0.3 },
        },
      ],
    })
    const results = await screen.findByRole('table', { name: /Instant moves/ })
    expect(within(results).getByText('Market -10%')).toBeInTheDocument()
    expect(within(results).getAllByText('-₹15,000.00').length).toBeGreaterThan(0)
    expect(screen.getByText('₹8,600.00')).toBeInTheDocument()
  })
})
