/** Types mirroring the backend's Pydantic schemas (app/schemas). Keep them in sync. */

export interface LivenessResponse {
  status: 'ok'
  app: string
  version: string
  environment: string
}

export interface DatabaseStatus {
  status: 'up' | 'down'
  latency_ms: number | null
  migration_revision: string | null
  error: string | null
}

export interface ReadinessResponse {
  status: 'ready' | 'not_ready'
  database: DatabaseStatus
}

/** The error envelope every backend error uses (app/core/errors.py). */
export interface ErrorEnvelope {
  error: {
    code: string
    message: string
    details: Record<string, unknown>
    request_id: string
  }
}

// ---------------------------------------------------------------- market data (Milestone 2)

export type Exchange = 'NSE' | 'BSE' | 'INDEX'
export type InstrumentType = 'EQUITY' | 'ETF' | 'INDEX' | 'MUTUAL_FUND'
export type FreshnessStatus = 'FRESH' | 'DELAYED' | 'STALE' | 'NO_DATA'
export type SyncStatus = 'RUNNING' | 'SUCCEEDED' | 'FAILED'

export interface Instrument {
  id: number
  symbol: string
  exchange: Exchange
  name: string
  isin: string | null
  instrument_type: InstrumentType
  sector: string | null
  industry: string | null
  currency: string
  data_provider: string | null
  last_synced_at: string | null
}

export interface InstrumentListItem extends Instrument {
  latest_trade_date: string | null
}

export interface InstrumentSearchResponse {
  items: InstrumentListItem[]
  total: number
  limit: number
  offset: number
  source: string
}

export interface Freshness {
  status: FreshnessStatus
  latest_trade_date: string | null
  expected_trade_date: string
  lag_weekdays: number | null
  last_synced_at: string | null
  message: string
}

export interface PriceBar {
  trade_date: string
  open: number
  high: number
  low: number
  close: number
  adj_close: number | null
  volume: number | null
}

export interface PriceHistory {
  symbol: string
  name: string
  source: string
  provider_label: string
  is_synthetic: boolean
  disclaimer: string
  start: string | null
  end: string | null
  count: number
  served_from_cache: boolean
  freshness: Freshness
  bars: PriceBar[]
}

export interface ValidationIssue {
  trade_date: string | null
  severity: 'ERROR' | 'WARNING' | 'INFO'
  code: string
  message: string
}

export interface QualitySummary {
  rows_received?: number
  rows_accepted?: number
  rows_rejected?: number
  counts_by_code?: Record<string, number>
  counts_by_severity?: Record<string, number>
  issues?: ValidationIssue[]
  issues_truncated?: boolean
  missing_dates_count?: number
  missing_dates_sample?: string[]
  calendar_source?: string
  note?: string
}

export interface SyncRun {
  id: number
  symbol: string
  provider: string
  trigger: 'MANUAL' | 'SCHEDULED' | 'REGISTRATION'
  status: SyncStatus
  requested_start: string
  requested_end: string
  rows_received: number
  rows_inserted: number
  rows_updated: number
  rows_rejected: number
  issues: QualitySummary
  error_code: string | null
  error_message: string | null
  started_at: string
  finished_at: string | null
}

export interface SourceCoverage {
  source: string
  is_synthetic: boolean
  bar_count: number
  first_date: string
  last_date: string
}

export interface DataStatus {
  symbol: string
  source: string
  is_synthetic: boolean
  freshness: Freshness
  coverage: SourceCoverage[]
  quality: QualitySummary
  recent_runs: SyncRun[]
}

export interface Provider {
  name: string
  label: string
  is_synthetic: boolean
  description: string
  disclaimer: string
  is_default: boolean
}

// --- Milestone 3: auth & portfolios --------------------------------------------------------

/** Money, prices and quantities arrive as decimal strings ("1341.5000") to keep every paisa. */
export type DecimalString = string

export interface User {
  id: string
  email: string
  full_name: string
  role: 'USER' | 'ADMIN'
  created_at: string
  last_login_at: string | null
}

export interface TokenResponse {
  access_token: string
  token_type: 'bearer'
  expires_in: number
  user: User
}

export interface Benchmark {
  code: string
  name: string
  symbol: string
}

export type TransactionType =
  'BUY' | 'SELL' | 'DEPOSIT' | 'WITHDRAWAL' | 'DIVIDEND' | 'SPLIT_ADJUSTMENT'

export interface Portfolio {
  id: string
  name: string
  description: string | null
  base_currency: string
  benchmark_code: string | null
  status: 'ACTIVE' | 'ARCHIVED'
  inception_date: string | null
  created_at: string
  transaction_count: number
}

export interface Transaction {
  id: string
  sequence: number
  txn_type: TransactionType
  trade_date: string
  settlement_date: string | null
  symbol: string | null
  instrument_name: string | null
  quantity: DecimalString | null
  price: DecimalString | null
  gross_amount: DecimalString
  fees: DecimalString
  taxes: DecimalString
  net_cash_amount: DecimalString
  split_ratio: DecimalString | null
  notes: string | null
  status: 'ACTIVE' | 'REVERSED'
  reverses_transaction_id: string | null
  created_at: string
}

export interface TransactionPage {
  items: Transaction[]
  total: number
  limit: number
  offset: number
}

export interface TransactionResult {
  transaction: Transaction
  warnings: string[]
}

export interface TransactionInput {
  txn_type: TransactionType
  trade_date: string
  symbol?: string
  quantity?: string
  price?: string
  amount?: string
  split_ratio?: string
  fees?: string
  taxes?: string
  notes?: string
}

export interface Holding {
  symbol: string
  name: string
  sector: string | null
  quantity: DecimalString
  average_cost: DecimalString
  total_cost: DecimalString
  realized_pnl: DecimalString
  dividends: DecimalString
  last_transaction_date: string | null
  last_price: DecimalString | null
  price_date: string | null
  market_value: DecimalString | null
  unrealized_pnl: DecimalString | null
  unrealized_pct: DecimalString | null
  weight: DecimalString | null
}

export interface PortfolioSummary {
  portfolio_id: string
  price_source: string
  prices_synthetic: boolean
  oldest_price_date: string | null
  cash: DecimalString
  net_contributions: DecimalString
  invested_cost: DecimalString
  market_value: DecimalString | null
  total_value: DecimalString | null
  unrealized_pnl: DecimalString | null
  realized_pnl: DecimalString
  dividends: DecimalString
  fees_and_taxes: DecimalString
  total_pnl: DecimalString | null
  missing_prices: string[]
  holdings: Holding[]
  closed_positions: Holding[]
}

export interface ReconcileReport {
  ok: boolean
  cash_from_entries: DecimalString
  cash_from_replay: DecimalString
  holdings_checked: number
  differences: string[]
}
