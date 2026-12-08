import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as mlApi from '../../api/ml'
import { session } from '../../auth/session'
import { renderRoute, TEST_USER } from '../../test/renderWithProviders'
import type { MLModelDetail, MLModelSummary, MLTaskPredictions } from '../../types/api'

vi.mock('../../api/ml')
const mocked = vi.mocked(mlApi)

const VOL_MODEL: MLModelSummary = {
  id: 'm-vol',
  name: 'volatility_20d',
  version: 2,
  task: 'VOLATILITY_FORECAST',
  algorithm: 'ridge',
  status: 'DEPLOYED',
  created_at: '2026-12-08T06:00:00Z',
  deployed_at: '2026-12-08T06:00:00Z',
  train_start: '2022-12-13',
  train_end: '2026-11-05',
  test_end: '2026-11-05',
  primary_metric: 'rmse_log_vol',
  model_score: 0.3343,
  baseline: 'ewma',
  baseline_score: 0.3455,
  beats_baseline: true,
  stocks: 50,
  synthetic: false,
  mlflow_run_id: 'abcdef1234567890',
  model_uri: 'models:/volatility_20d/2',
}

const OUT_MODEL: MLModelSummary = {
  ...VOL_MODEL,
  id: 'm-out',
  name: 'outperform_nifty_5d',
  task: 'RETURN_FORECAST',
  algorithm: 'xgboost',
  status: 'TRAINED',
  deployed_at: null,
  primary_metric: 'log_loss',
  model_score: 0.6952,
  baseline: 'base_rate',
  baseline_score: 0.6932,
  beats_baseline: false,
}

const common = {
  assumptions: ['Features use only prices up to the close of the forecast date (no look-ahead).'],
  limitations: ['Educational prototype, not investment advice.'],
  last_price_date: '2026-12-07',
  stale: false,
}

const VOL: MLTaskPredictions = {
  ...common,
  task: 'volatility',
  label: 'Forecast annualised volatility over 20 trading days',
  horizon_days: 20,
  model: VOL_MODEL,
  deployed: true,
  message: null,
  as_of: '2026-12-07',
  rows: [
    {
      symbol: 'TCS.NS',
      name: 'Tata Consultancy Services Ltd',
      sector: 'Information Technology',
      prediction: 0.254,
      details: { current_vol_21d: 0.358, ewma_vol: 0.3 },
    },
    {
      symbol: 'ITC.NS',
      name: 'ITC Ltd',
      sector: 'Fast Moving Consumer Goods',
      prediction: 0.227,
      details: { current_vol_21d: 0.231, ewma_vol: 0.2 },
    },
  ],
  missing: { 'TITAN.NS': 'No price for 2026-12-07' },
}

const OUT: MLTaskPredictions = {
  ...common,
  task: 'outperform',
  label: 'Probability of beating NIFTY 50 over 5 trading days',
  horizon_days: 5,
  model: OUT_MODEL,
  deployed: false,
  message:
    'No model beat the naive baseline (base_rate) on unseen data in the latest training run.',
  as_of: null,
  rows: [],
  missing: {},
}

const DETAIL: MLModelDetail = {
  ...VOL_MODEL,
  description: 'Annualised volatility over the next 20 trading days',
  features: [{ name: 'vol_21d', description: 'Annualised volatility of the last 21 returns' }],
  hyperparameters: { alpha: 10 },
  candidates: [
    {
      name: 'ewma',
      label: 'EWMA volatility (lambda 0.94)',
      baseline: true,
      chosen: false,
      mean: { rmse_log_vol: 0.3455 },
      fold_scores: [0.34, 0.35],
      folds_beating_baseline: null,
    },
    {
      name: 'ridge',
      label: 'Ridge regression (alpha=10)',
      baseline: false,
      chosen: true,
      mean: { rmse_log_vol: 0.3343 },
      fold_scores: [0.33, 0.338],
      folds_beating_baseline: 2,
      passes_deploy_rule: true,
    },
  ],
  folds: [1, 2].map((fold) => ({
    fold,
    train_start: '2022-12-13',
    train_end: '2024-12-01',
    test_start: '2025-01-01',
    test_end: '2025-03-31',
    train_days: 504,
    test_days: 63,
  })),
  validation: { purge_days: 20 },
  deploy_rule: 'Deployed only if lower mean loss AND better in more than half of the test blocks.',
  data: { excluded: { 'TCS.BO': 'Same company as its NSE listing; counted once' } },
  assumptions: [],
  limitations: [],
}

beforeEach(() => {
  vi.resetAllMocks()
  mocked.getPredictions.mockImplementation((task) =>
    Promise.resolve(task === 'volatility' ? VOL : OUT),
  )
  mocked.getMLModel.mockResolvedValue(DETAIL)
  mocked.listMLModels.mockImplementation((task) =>
    Promise.resolve(task === 'volatility' ? [VOL_MODEL] : [OUT_MODEL]),
  )
})

describe('PredictionsPage', () => {
  it('shows deployed forecasts with their validation and names stocks without one', async () => {
    renderRoute('/predictions')
    const table = await screen.findByRole('table', { name: VOL.label }, { timeout: 10_000 })
    const rows = within(table).getAllByRole('row')
    expect(rows[1]).toHaveTextContent('TCS.NS') // highest forecast first
    expect(rows[1]).toHaveTextContent('25.4%')
    expect(rows[1]).toHaveTextContent('35.8%')
    expect(rows[1]).toHaveTextContent('-29%')
    expect(screen.getByText(/No forecast for 1 stock/)).toBeInTheDocument()
    expect(screen.getByText(/No price for 2026-12-07/)).toBeInTheDocument()
    expect(screen.getByText('0.3343 vs 0.3455 (ewma)')).toBeInTheDocument()

    const validation = await screen.findByRole('table', { name: /Walk-forward scores/ })
    expect(within(validation).getByText('best model')).toBeInTheDocument()
    expect(within(validation).getByText('2 / 2')).toBeInTheDocument()
    expect(within(validation).getByText('Passes')).toBeInTheDocument()
    expect(screen.getByText(/Deploy rule: Deployed only if/)).toBeInTheDocument()
    expect(screen.getByText(/Excluded: TCS.BO/)).toBeInTheDocument()
    // Not an admin: no training controls.
    expect(screen.queryByRole('button', { name: 'Train and validate' })).not.toBeInTheDocument()
  }, 20_000) // first render lazy-loads the page and the chart library: slow under a full run

  it('shows no forecast, and says why, when no model beat its baseline', async () => {
    renderRoute('/predictions')
    await screen.findByRole('table', { name: VOL.label }, { timeout: 10_000 })
    await userEvent.click(screen.getByRole('button', { name: 'Beat NIFTY 50 (5 days)' }))
    expect(await screen.findAllByText(/No model beat the naive baseline/)).not.toHaveLength(0)
    expect(screen.queryByRole('table', { name: OUT.label })).not.toBeInTheDocument()
    expect(screen.getAllByText('TRAINED').length).toBeGreaterThan(0)
  }, 20_000)

  it('lets an admin queue training and reports the outcome', async () => {
    mocked.trainModels.mockResolvedValue({ task_id: 'job-1' })
    mocked.getJob.mockResolvedValue({
      task_id: 'job-1',
      state: 'SUCCESS',
      result: {
        models: [
          { name: 'volatility_20d', version: 3, status: 'DEPLOYED', beats_baseline: true },
          { name: 'outperform_nifty_5d', version: 3, status: 'TRAINED', beats_baseline: false },
        ],
      },
    })
    renderRoute('/predictions')
    session.signIn({ ...TEST_USER, role: 'ADMIN' }, 'test-access-token')
    await userEvent.click(await screen.findByRole('button', { name: 'Train and validate' }))
    expect(mocked.trainModels.mock.calls[0]?.[0]).toEqual(['volatility', 'outperform'])
    expect(await screen.findByText(/volatility_20d v3: DEPLOYED/)).toBeInTheDocument()
    expect(screen.getByText(/outperform_nifty_5d v3: TRAINED/)).toHaveTextContent(
      'did not beat its baseline',
    )
  })
})
