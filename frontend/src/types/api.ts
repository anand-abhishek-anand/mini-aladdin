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
