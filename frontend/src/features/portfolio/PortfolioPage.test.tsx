import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../api/client'
import * as marketApi from '../../api/market'
import * as api from '../../api/portfolios'
import { renderRoute } from '../../test/renderWithProviders'
import type { Portfolio, PortfolioSummary, Transaction } from '../../types/api'

vi.mock('../../api/portfolios')
vi.mock('../../api/market')
const mocked = vi.mocked(api)

const ID = 'p-1'
const PORTFOLIO: Portfolio = {
  id: ID,
  name: 'Core India',
  description: null,
  base_currency: 'INR',
  benchmark_code: 'NIFTY50',
  status: 'ACTIVE',
  inception_date: '2024-01-01',
  created_at: '2026-12-01T00:00:00Z',
  transaction_count: 2,
}

// The worked example from the backend tests and the teaching note.
const SUMMARY: PortfolioSummary = {
  portfolio_id: ID,
  price_source: 'yfinance',
  prices_synthetic: false,
  oldest_price_date: '2024-05-02',
  cash: '53066.0000',
  net_contributions: '90000.0000',
  invested_cost: '38280.0000',
  market_value: '39000.0000',
  total_value: '92066.0000',
  unrealized_pnl: '720.0000',
  realized_pnl: '1211.0000',
  dividends: '135.0000',
  fees_and_taxes: '84.0000',
  total_pnl: '2066.0000',
  missing_prices: [],
  holdings: [
    {
      symbol: 'RELIANCE.NS',
      name: 'Reliance Industries Ltd',
      sector: 'Energy',
      quantity: '30.000000',
      average_cost: '1276.000000',
      total_cost: '38280.0000',
      realized_pnl: '1211.0000',
      dividends: '135.0000',
      last_transaction_date: '2024-04-01',
      last_price: '1300.0000',
      price_date: '2024-05-02',
      market_value: '39000.0000',
      unrealized_pnl: '720.0000',
      unrealized_pct: '0.018809',
      weight: '1.000000',
    },
  ],
  closed_positions: [],
}

function txn(overrides: Partial<Transaction>): Transaction {
  return {
    id: 't-1',
    sequence: 1,
    txn_type: 'DEPOSIT',
    trade_date: '2024-01-01',
    settlement_date: null,
    symbol: null,
    instrument_name: null,
    quantity: null,
    price: null,
    gross_amount: '100000.0000',
    fees: '0.0000',
    taxes: '0.0000',
    net_cash_amount: '100000.0000',
    split_ratio: null,
    notes: null,
    status: 'ACTIVE',
    reverses_transaction_id: null,
    created_at: '2026-12-01T00:00:00Z',
    ...overrides,
  }
}

const BUY = txn({
  id: 't-2',
  sequence: 2,
  txn_type: 'BUY',
  trade_date: '2024-01-02',
  symbol: 'RELIANCE.NS',
  quantity: '10.000000',
  price: '2500.0000',
  gross_amount: '25000.0000',
  fees: '20.0000',
  net_cash_amount: '-25020.0000',
})

describe('PortfolioPage', () => {
  beforeAll(async () => {
    await import('./PortfolioPage') // lazy route: warm the module once
  })

  beforeEach(() => {
    vi.resetAllMocks()
    mocked.getPortfolio.mockResolvedValue(PORTFOLIO)
    mocked.getSummary.mockResolvedValue(SUMMARY)
    mocked.listTransactions.mockResolvedValue({ items: [BUY, txn({})], total: 2, limit: 200, offset: 0 })
    mocked.reconcile.mockResolvedValue({
      ok: true,
      cash_from_entries: '53066',
      cash_from_replay: '53066',
      holdings_checked: 1,
      differences: [],
    })
    vi.mocked(marketApi.searchInstruments).mockResolvedValue({
      items: [],
      total: 0,
      limit: 100,
      offset: 0,
      source: 'yfinance',
    })
  })

  it('shows the hand-computed summary, holdings and ledger', async () => {
    renderRoute(`/portfolios/${ID}`)
    expect(await screen.findByRole('heading', { name: 'Core India' })).toBeInTheDocument()

    const tile = (label: string) => screen.getByText(label).parentElement as HTMLElement
    await screen.findByText('₹92,066.00')
    expect(tile('Total value')).toHaveTextContent('₹92,066.00')
    expect(tile('Cash')).toHaveTextContent('₹53,066.00')
    expect(tile('Unrealized P&L')).toHaveTextContent('+₹720.00')
    expect(tile('Realized P&L')).toHaveTextContent('+₹1,211.00')
    expect(tile('Total P&L')).toHaveTextContent('+₹2,066.00')

    const holdings = screen.getByRole('region', { name: 'Holdings' })
    expect(within(holdings).getByRole('link', { name: 'RELIANCE.NS' })).toHaveAttribute(
      'href',
      '/market/RELIANCE.NS',
    )
    expect(within(holdings).getByText('₹1,276.00')).toBeInTheDocument()

    const ledger = screen.getByRole('region', { name: 'Transactions' })
    expect(within(ledger).getByText('10 @ ₹2,500.00')).toBeInTheDocument()
    expect(within(ledger).getByText('−₹25,020.00')).toBeInTheDocument()
    expect(await screen.findByText('Ledger reconciled')).toBeInTheDocument()
  })

  it('refuses to guess a value when a price is missing', async () => {
    mocked.getSummary.mockResolvedValue({
      ...SUMMARY,
      market_value: null,
      total_value: null,
      unrealized_pnl: null,
      total_pnl: null,
      missing_prices: ['RELIANCE.NS'],
    })
    renderRoute(`/portfolios/${ID}`)
    const note = await screen.findByText(/No stored yfinance price for RELIANCE.NS/)
    expect(note).toHaveTextContent('not shown rather than guessed')
  })

  it('sends only the fields that apply to the type, as strings', async () => {
    const user = userEvent.setup()
    mocked.createTransaction.mockResolvedValue({ transaction: BUY, warnings: ['Price 13415 is 900% away'] })
    renderRoute(`/portfolios/${ID}`)
    const form = await screen.findByRole('form', { name: 'Record a transaction' })

    await user.selectOptions(within(form).getByLabelText('Type'), 'BUY')
    await user.clear(within(form).getByLabelText('Trade date'))
    await user.type(within(form).getByLabelText('Trade date'), '2024-01-02')
    await user.type(within(form).getByLabelText('Symbol'), 'reliance.ns')
    await user.type(within(form).getByLabelText('Quantity'), '10')
    await user.type(within(form).getByLabelText('Price (₹)'), '2500')
    await user.type(within(form).getByLabelText('Fees (₹) (optional)'), '20')
    expect(within(form).getByText(/Cash effect: −₹25,020.00/)).toBeInTheDocument()
    await user.click(within(form).getByRole('button', { name: 'Save transaction' }))

    expect(mocked.createTransaction).toHaveBeenCalledWith(ID, {
      txn_type: 'BUY',
      trade_date: '2024-01-02',
      symbol: 'RELIANCE.NS',
      quantity: '10',
      price: '2500',
      fees: '20',
    })
    expect(await within(form).findByText(/Recorded buy RELIANCE.NS/)).toBeInTheDocument()
    expect(within(form).getByText(/900% away/)).toBeInTheDocument()
  })

  it('explains ledger rejections with the date where they break', async () => {
    const user = userEvent.setup()
    mocked.createTransaction.mockRejectedValue(
      new ApiError({
        message: 'Cash would go negative on 2024-03-01 (short by 300.00)',
        status: 422,
        code: 'INSUFFICIENT_CASH',
        details: { trade_date: '2024-03-01' },
      }),
    )
    renderRoute(`/portfolios/${ID}`)
    const form = await screen.findByRole('form', { name: 'Record a transaction' })
    await user.selectOptions(within(form).getByLabelText('Type'), 'WITHDRAWAL')
    await user.type(within(form).getByLabelText('Amount (₹)'), '500')
    await user.click(within(form).getByRole('button', { name: 'Save transaction' }))
    const alert = await within(form).findByRole('alert')
    expect(alert).toHaveTextContent('Cash would go negative')
    expect(alert).toHaveTextContent('the problem appears on 01 Mar 2024')
  })

  it('reverses a transaction with a reason', async () => {
    const user = userEvent.setup()
    mocked.reverseTransaction.mockResolvedValue(txn({ id: 't-3', reverses_transaction_id: 't-2' }))
    renderRoute(`/portfolios/${ID}`)
    await user.click(await screen.findByRole('button', { name: /Reverse buy of 02 Jan 2024/ }))
    await user.type(screen.getByLabelText('Reason for reversal'), 'wrong quantity')
    await user.click(screen.getByRole('button', { name: 'Confirm reversal' }))
    expect(mocked.reverseTransaction).toHaveBeenCalledWith(ID, 't-2', 'wrong quantity')
  })

  it("shows not-found for someone else's portfolio", async () => {
    mocked.getPortfolio.mockRejectedValue(
      new ApiError({ message: 'Portfolio not found', status: 404, code: 'PORTFOLIO_NOT_FOUND' }),
    )
    renderRoute(`/portfolios/${ID}`)
    expect(await screen.findByRole('alert')).toHaveTextContent('Portfolio not found')
  })
})

describe('PortfoliosPage', () => {
  beforeAll(async () => {
    await import('./PortfoliosPage')
  })

  beforeEach(() => {
    vi.resetAllMocks()
    mocked.listBenchmarks.mockResolvedValue([
      { code: 'NIFTY50', name: 'NIFTY 50', symbol: '^NSEI' },
      { code: 'SENSEX', name: 'S&P BSE SENSEX', symbol: '^BSESN' },
    ])
  })

  it('lists portfolios and creates a new one', async () => {
    const user = userEvent.setup()
    mocked.listPortfolios.mockResolvedValue([PORTFOLIO])
    mocked.createPortfolio.mockResolvedValue({ ...PORTFOLIO, id: 'p-2', name: 'Long term' })
    renderRoute('/portfolios')

    expect(await screen.findByRole('link', { name: /Core India/ })).toHaveAttribute('href', `/portfolios/${ID}`)
    await user.type(screen.getByLabelText('Name'), 'Long term')
    await screen.findByRole('option', { name: 'S&P BSE SENSEX' })
    await user.selectOptions(screen.getByLabelText('Benchmark'), 'SENSEX')
    await user.click(screen.getByRole('button', { name: 'Create' }))
    expect(mocked.createPortfolio).toHaveBeenCalledWith({ name: 'Long term', benchmark_code: 'SENSEX' })
  })
})
