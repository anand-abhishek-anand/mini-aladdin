import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../api/client'
import * as marketApi from '../../api/market'
import { renderRoute } from '../../test/renderWithProviders'
import type { DataStatus, Freshness, PriceHistory, Provider, SyncRun } from '../../types/api'

vi.mock('../../api/market')
const api = vi.mocked(marketApi)

const PROVIDERS: Provider[] = [
  {
    name: 'yfinance',
    label: 'Yahoo Finance',
    is_synthetic: false,
    description: 'Free end-of-day data',
    disclaimer: 'Unofficial, delayed end-of-day data.',
    is_default: true,
  },
  {
    name: 'demo',
    label: 'Demo (synthetic)',
    is_synthetic: true,
    description: 'Generated prices',
    disclaimer: 'These prices are generated, not real.',
    is_default: false,
  },
]

const FRESH: Freshness = {
  status: 'FRESH',
  latest_trade_date: '2026-12-08',
  expected_trade_date: '2026-12-08',
  lag_weekdays: 0,
  last_synced_at: '2026-12-08T13:30:00Z',
  message: 'Latest bar is for the expected trading day.',
}

function history(overrides: Partial<PriceHistory> = {}): PriceHistory {
  return {
    symbol: 'RELIANCE.NS',
    name: 'Reliance Industries Ltd',
    source: 'yfinance',
    provider_label: 'Yahoo Finance',
    is_synthetic: false,
    disclaimer: '',
    start: null,
    end: null,
    count: 2,
    served_from_cache: false,
    freshness: FRESH,
    bars: [
      { trade_date: '2026-12-07', open: 100, high: 110, low: 95, close: 100, adj_close: 100, volume: 1000 },
      { trade_date: '2026-12-08', open: 101, high: 112, low: 99, close: 110, adj_close: 110, volume: 2000 },
    ],
    ...overrides,
  }
}

const STATUS: DataStatus = {
  symbol: 'RELIANCE.NS',
  source: 'yfinance',
  is_synthetic: false,
  freshness: FRESH,
  coverage: [
    { source: 'yfinance', is_synthetic: false, bar_count: 2, first_date: '2026-12-07', last_date: '2026-12-08' },
  ],
  quality: { rows_received: 2, counts_by_code: {}, issues: [], calendar_source: 'benchmark' },
  recent_runs: [],
}

const RUN: SyncRun = {
  id: 1,
  symbol: 'RELIANCE.NS',
  provider: 'yfinance',
  trigger: 'MANUAL',
  status: 'SUCCEEDED',
  requested_start: '2026-12-01',
  requested_end: '2026-12-08',
  rows_received: 5,
  rows_inserted: 3,
  rows_updated: 0,
  rows_rejected: 1,
  issues: {},
  error_code: null,
  error_message: null,
  started_at: '2026-12-08T13:30:00Z',
  finished_at: '2026-12-08T13:30:05Z',
}

describe('MarketDataPage', () => {
  // The route is lazy-loaded; import it once up front so the first test isn't timing a cold import.
  beforeAll(async () => {
    await import('./MarketDataPage')
  })

  beforeEach(() => {
    vi.resetAllMocks()
    api.getProviders.mockResolvedValue(PROVIDERS)
    api.searchInstruments.mockResolvedValue({
      items: [
        {
          symbol: 'RELIANCE.NS',
          name: 'Reliance Industries Ltd',
          exchange: 'NSE',
          instrument_type: 'EQUITY',
          latest_trade_date: '2026-12-08',
        } as never,
      ],
      total: 1,
      limit: 100,
      offset: 0,
      source: 'yfinance',
    })
    api.getPriceHistory.mockResolvedValue(history())
    api.getDataStatus.mockResolvedValue(STATUS)
  })

  it('shows an empty state and the instrument list on /market', async () => {
    renderRoute('/market')
    expect(await screen.findByRole('heading', { name: 'Market data' })).toBeInTheDocument()
    const link = await screen.findByRole('link', { name: /RELIANCE\.NS/ })
    expect(link).toHaveAttribute('href', '/market/RELIANCE.NS')
  })

  it('renders history, stats, freshness and quality for an instrument', async () => {
    renderRoute('/market/RELIANCE.NS')

    expect(await screen.findByRole('heading', { name: 'Reliance Industries Ltd' })).toBeInTheDocument()
    expect(screen.getByText('Up to date')).toBeInTheDocument()
    expect(screen.getByText('+10.00%')).toBeInTheDocument() // 100 → 110
    expect(screen.getByText(/Unofficial, delayed/)).toBeInTheDocument()
    expect(screen.queryByText(/Synthetic demo data/)).not.toBeInTheDocument()
    expect(await screen.findByText('No issues found.')).toBeInTheDocument()
    expect(api.getPriceHistory).toHaveBeenCalledWith(
      'RELIANCE.NS',
      expect.objectContaining({ source: 'yfinance' }),
    )
  })

  it('decodes encoded index symbols from the URL', async () => {
    renderRoute('/market/%5ENSEI')
    await screen.findByRole('heading', { name: 'Reliance Industries Ltd' })
    expect(api.getPriceHistory).toHaveBeenCalledWith('^NSEI', expect.anything())
  })

  it('labels synthetic data clearly when the demo source is chosen', async () => {
    const user = userEvent.setup()
    renderRoute('/market/RELIANCE.NS')
    await screen.findByRole('heading', { name: 'Reliance Industries Ltd' })

    api.getPriceHistory.mockResolvedValue(history({ source: 'demo', is_synthetic: true }))
    await user.selectOptions(screen.getByLabelText(/Data source/), 'demo')

    const note = await screen.findByRole('note')
    expect(note).toHaveTextContent('Synthetic demo data')
    expect(note).toHaveTextContent('These prices are generated, not real.')
    expect(api.getPriceHistory).toHaveBeenLastCalledWith(
      'RELIANCE.NS',
      expect.objectContaining({ source: 'demo' }),
    )
  })

  it('requests all history when "All" is pressed', async () => {
    const user = userEvent.setup()
    renderRoute('/market/RELIANCE.NS')
    await screen.findByRole('heading', { name: 'Reliance Industries Ltd' })

    const ranges = screen.getByRole('group', { name: 'Date range' })
    await user.click(within(ranges).getByRole('button', { name: 'All' }))

    expect(within(ranges).getByRole('button', { name: 'All' })).toHaveAttribute('aria-pressed', 'true')
    expect(api.getPriceHistory).toHaveBeenLastCalledWith('RELIANCE.NS', {
      source: 'yfinance',
      start: undefined,
    })
  })

  it('syncs and reports inserted/rejected counts', async () => {
    const user = userEvent.setup()
    api.syncInstrument.mockResolvedValue(RUN)
    renderRoute('/market/RELIANCE.NS')

    await user.click(await screen.findByRole('button', { name: 'Sync from Yahoo Finance' }))

    expect(await screen.findByText(/Synced: 3 new, 0 updated,/)).toBeInTheDocument()
    expect(api.syncInstrument).toHaveBeenCalledWith('RELIANCE.NS', 'yfinance')
  })

  it('shows provider errors from a failed sync', async () => {
    const user = userEvent.setup()
    api.syncInstrument.mockRejectedValue(
      new ApiError({ message: 'Yahoo Finance is rate limiting.', status: 502, code: 'RATE_LIMITED' }),
    )
    renderRoute('/market/RELIANCE.NS')

    await user.click(await screen.findByRole('button', { name: 'Sync from Yahoo Finance' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Sync failed (RATE_LIMITED): Yahoo Finance is rate limiting.',
    )
  })

  it('offers a first sync when nothing is stored for the source', async () => {
    api.getPriceHistory.mockResolvedValue(
      history({
        count: 0,
        bars: [],
        freshness: { ...FRESH, status: 'NO_DATA', latest_trade_date: null, lag_weekdays: null },
      }),
    )
    renderRoute('/market/RELIANCE.NS')
    expect(await screen.findByText(/No Yahoo Finance prices are stored/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Sync from Yahoo Finance' })).toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'Date range' })).not.toBeInTheDocument()
  })

  it('explains an empty date range when older data exists', async () => {
    api.getPriceHistory.mockResolvedValue(history({ count: 0, bars: [] }))
    renderRoute('/market/RELIANCE.NS')
    expect(await screen.findByText(/No bars in this date range/)).toBeInTheDocument()
  })
})
