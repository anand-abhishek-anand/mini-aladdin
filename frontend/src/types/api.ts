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

// --- Milestone 4: analytics -----------------------------------------------------------
// Statistics (returns, ratios) are JSON numbers; money stays a decimal string.

export interface Metric {
  key: string
  label: string
  value: number | null
  kind: 'percent' | 'ratio'
  annualised: boolean
  unavailable_reason: string | null
  description: string
}

export interface SeriesPoint {
  date: string
  total_value: DecimalString | null
  cash: DecimalString
  market_value: DecimalString | null
  net_contributions: DecimalString
  external_flow: DecimalString
  daily_return: number | null
  log_return: number | null
  cumulative_return: number | null
  benchmark_cumulative_return: number | null
  drawdown: number | null
  rolling_volatility: number | null
  rolling_sharpe: number | null
  is_complete: boolean
}

export interface PeriodReturn {
  period: string
  start: string
  end: string
  portfolio: number
  benchmark: number | null
  observations: number
  partial: boolean
}

export interface Contribution {
  symbol: string
  name: string
  sector: string | null
  pnl: DecimalString
  contribution: number
}

export interface AllocationSlice {
  label: string
  value: DecimalString
  weight: number
}

export interface PerformanceReport {
  portfolio_id: string
  price_source: string
  prices_synthetic: boolean
  benchmark_code: string | null
  benchmark_name: string | null
  start: string
  end: string
  observations: number
  start_value: DecimalString
  end_value: DecimalString | null
  net_external_flows: DecimalString
  investment_gain: DecimalString | null
  metrics: Metric[]
  max_drawdown: {
    depth: number
    peak: string | null
    trough: string
    recovered: string | null
  } | null
  series: SeriesPoint[]
  monthly_returns: PeriodReturn[]
  annual_returns: PeriodReturn[]
  contributions: Contribution[]
  contribution_residual: number | null
  allocation: {
    as_of: string
    by_asset_class: AllocationSlice[]
    by_sector: AllocationSlice[]
    by_holding: AllocationSlice[]
  } | null
  warnings: string[]
  assumptions: {
    risk_free_rate_annual: number
    periods_per_year: number
    min_observations: number
    rolling_window: number
    max_stale_days: number
    calendar: string
    notes: string[]
  }
}

export interface CorrelationReport {
  portfolio_id: string
  price_source: string
  symbols: string[]
  start: string | null
  end: string | null
  observations: number
  correlation: number[][]
  covariance: number[][]
  volatility: number[]
  excluded: string[]
  notes: string[]
}

// --- Risk (Milestone 5) ----------------------------------------------------------------------
// Money fields are strings (Decimal); statistics are numbers. VaR/CVaR are positive losses.

export type RiskMethod = 'historical' | 'parametric' | 'monte_carlo'

export interface VaRRequest {
  confidence_levels?: number[]
  horizon_days?: number
  lookback_days?: number | null
  simulations?: number | null
  seed?: number | null
  distribution?: 'normal' | 'student_t'
  degrees_of_freedom?: number
  include_mean?: boolean
}

export interface VaREstimate {
  confidence: number
  var: number
  var_amount: string
  cvar: number
  cvar_amount: string
  tail_count: number
  sampling_band_amount: string | null
  statement: string
}

export interface HistogramBin {
  start: number
  end: number
  count: number
}

export interface MethodResult {
  run_id: string
  method: RiskMethod
  model: string
  observations: number
  estimates: VaREstimate[]
  worst_loss_in_sample: number | null
  distribution: HistogramBin[]
  parameters: Record<string, unknown>
  assumptions: string[]
  limitations: string[]
}

export interface AssetRisk {
  instrument_id: number
  symbol: string
  name: string
  sector: string | null
  market_value: string
  weight: number
  volatility: number
  beta: number | null
  marginal_contribution: number
  risk_share: number
  component_var_amount: string
  standalone_var_amount: string
  observations: number
}

export interface RiskDecomposition {
  run_id: string
  confidence: number
  volatility: number
  daily_sigma: number
  diversification_ratio: number
  diversified_var_amount: string
  undiversified_var_amount: string
  average_correlation: number | null
  assets: AssetRisk[]
  concentration: {
    hhi: number
    effective_holdings: number
    top_holding_weight: number
    top_five_weight: number
    sector_weights: Record<string, number>
    sector_hhi: number
    flags: string[]
  }
  downside: {
    semi_deviation: number
    worst_day: number
    worst_day_date: string
    worst_window: number
    worst_window_end: string
    share_of_down_days: number
  }
  assumptions: string[]
  limitations: string[]
}

export interface RiskReport {
  portfolio_id: string
  run_group: string
  created_at: string
  price_source: string
  prices_synthetic: boolean
  as_of: string
  total_value: string
  cash: string
  invested_value: string
  data_start: string
  data_end: string
  observations: number
  horizon_days: number
  lookback_days: number
  confidence_levels: number[]
  methods: MethodResult[]
  decomposition: RiskDecomposition
  warnings: string[]
  notes: string[]
}

export type ScenarioKind = 'price' | 'historical' | 'risk_model'

export interface Scenario {
  key: string
  name: string
  description: string
  kind: ScenarioKind
  market_shock: number | null
  sector_shocks: Record<string, number>
  symbol_shocks: Record<string, number>
  beta_scaled: boolean
  illustrative: boolean
}

export interface ScenarioLibrary {
  scenarios: Scenario[]
  sectors: string[]
  symbols: string[]
  all_sectors: string[]
}

export interface CustomScenarioInput {
  name: string
  description?: string
  market_shock?: number | null
  sector_shocks?: Record<string, number>
  symbol_shocks?: Record<string, number>
  beta_scaled?: boolean
}

export interface StressRequest {
  scenario_keys?: string[]
  custom?: CustomScenarioInput[]
  horizon_days?: number
}

export interface StressLine {
  symbol: string
  sector: string | null
  value_before: string
  shock: number
  rule: string
  pnl: string
  value_after: string
}

export interface StressResult {
  scenario: Scenario
  total_value_before: string
  pnl: string
  pnl_pct: number
  total_value_after: string
  lines: StressLine[]
  notes: string[]
}

export interface ModelStress {
  key: string
  name: string
  description: string
  confidence: number
  horizon_days: number
  base_var_amount: string
  stressed_var_amount: string
  change_pct: number
}

export interface StressReport {
  run_id: string
  portfolio_id: string
  created_at: string
  price_source: string
  prices_synthetic: boolean
  as_of: string
  total_value: string
  cash: string
  results: StressResult[]
  risk_model_stresses: ModelStress[]
  unavailable: string[]
  warnings: string[]
  assumptions: string[]
  limitations: string[]
}

export interface RiskRunSummary {
  id: string
  analysis_type:
    'HISTORICAL_VAR' | 'PARAMETRIC_VAR' | 'MONTE_CARLO_VAR' | 'STRESS_TEST' | 'RISK_DECOMPOSITION'
  model: string
  confidence_level: number | null
  horizon_days: number | null
  data_start: string | null
  data_end: string | null
  created_at: string
  headline: string
}

// --- Machine learning (Milestone 6) ---------------------------------------------------------

export type MLTaskKey = 'outperform' | 'volatility'

export interface MLTaskInfo {
  key: MLTaskKey
  model_name: string
  description: string
  prediction_label: string
  horizon_days: number
  kind: 'classification' | 'regression'
  primary_metric: string
  baselines: string[]
  candidates: string[]
}

export type MLModelStatus = 'TRAINED' | 'VALIDATED' | 'DEPLOYED' | 'RETIRED'

export interface MLModelSummary {
  id: string
  name: string
  version: number
  task: string
  algorithm: string
  status: MLModelStatus
  created_at: string
  deployed_at: string | null
  train_start: string | null
  train_end: string | null
  test_end: string | null
  primary_metric: string
  model_score: number | null
  baseline: string | null
  baseline_score: number | null
  beats_baseline: boolean
  stocks: number | null
  synthetic: boolean
  mlflow_run_id: string | null
  model_uri: string | null
}

export interface MLCandidateScore {
  name: string
  label: string
  baseline: boolean
  chosen: boolean
  mean: Record<string, number | null>
  fold_scores: (number | null)[]
  folds_beating_baseline: number | null
  passes_deploy_rule?: boolean | null
}

export interface MLFold {
  fold: number
  train_start: string
  train_end: string
  test_start: string
  test_end: string
  train_days: number
  test_days: number
}

export interface MLModelDetail extends MLModelSummary {
  deploy_rule?: string | null
  description: string | null
  features: { name: string; description: string }[]
  hyperparameters: Record<string, unknown>
  candidates: MLCandidateScore[]
  folds: MLFold[]
  validation: Record<string, unknown>
  data: {
    source?: string
    synthetic?: boolean
    stocks?: number
    excluded?: Record<string, string>
    first_feature_date?: string
    last_price_date?: string
    labelled_rows?: number
  }
  assumptions: string[]
  limitations: string[]
}

export interface MLPredictionRow {
  symbol: string
  name: string
  sector: string | null
  prediction: number
  details: Record<string, number | string | boolean>
}

export interface MLTaskPredictions {
  task: MLTaskKey
  label: string
  horizon_days: number
  model: MLModelSummary | null
  deployed: boolean
  message: string | null
  as_of: string | null
  last_price_date: string | null
  stale: boolean
  rows: MLPredictionRow[]
  missing: Record<string, string>
  assumptions: string[]
  limitations: string[]
}

// --- Portfolio optimisation (Milestone 8) ----------------------------------------------------

export interface OptimizationRequest {
  symbols: string[]
  max_weight: number
  min_weight: number
  max_sector: number | null
  max_turnover: number | null
  window_days: 252 | 504 | 756
  cost_rate: number
}

interface OptimizationStock {
  symbol: string
  name: string
  sector: string | null
}

export interface OptimizationUniverse {
  as_of: string
  invested_value: string
  cash: string
  holdings: (OptimizationStock & { weight: number; market_value: string })[]
  candidates: OptimizationStock[]
}

export interface OptimizedPortfolio {
  method: string
  label: string
  description: string
  available: boolean
  reason: string | null
  adjusted: boolean
  expected_return: number | null
  volatility: number | null
  sharpe: number | null
  effective_holdings: number | null
  turnover: number | null
  traded_amount: string | null
  cost_amount: string | null
  positions: {
    symbol: string
    weight: number
    change: number
    trade_amount: string
    risk_share: number
  }[]
}

export interface OptimizationStrategy {
  method: string
  label: string
  annual_return: number
  volatility: number
  sharpe: number | null
  sharpe_error: number | null
  max_drawdown: number
  average_turnover: number | null
  total_cost: number | null
  promised_return: number | null
  promised_volatility: number | null
  relaxed_turnover: number
  fallbacks: number
}

export interface OptimizationBacktest {
  available: boolean
  reason: string | null
  start: string | null
  end: string | null
  days: number
  rebalances: number
  rebalance_days: number
  strategies: OptimizationStrategy[]
  curve_dates: string[]
  curves: Record<string, number[]>
}

export interface OptimizationReport {
  portfolio_id: string
  run_group: string
  created_at: string
  price_source: string
  prices_synthetic: boolean
  as_of: string
  invested_value: string
  cash: string
  request: OptimizationRequest
  risk_free_rate: number
  data_start: string
  data_end: string
  observations: number
  mean_shrinkage: number
  covariance_shrinkage: number
  assets: (OptimizationStock & {
    held: boolean
    current_weight: number
    expected_return: number
    sample_return: number
    return_error: number
    volatility: number
  })[]
  current: OptimizedPortfolio
  portfolios: OptimizedPortfolio[]
  frontier: { volatility: number; expected_return: number }[]
  backtest: OptimizationBacktest
  warnings: string[]
  assumptions: string[]
  limitations: string[]
}

export interface OptimizationRunSummary {
  run_group: string
  created_at: string
  stocks: number
  headline: string
}

// --- Explainability (Milestone 7) -----------------------------------------------------------

export interface MLGroupImportance {
  key: string
  label: string
  mean_abs_shap: number
  typical_effect: number
  loss_increase: number
  folds_helped: number
}

export interface MLFeatureImportance extends Omit<MLGroupImportance, 'key' | 'label'> {
  name: string
  description: string
  group: string
  share: number
  direction: number | null
}

export interface MLGlobalExplanation {
  model: MLModelSummary
  available: boolean
  message: string | null
  effect_on: string
  base_value: number | null
  rows: number | null
  start: string | null
  end: string | null
  permutation_metric: string | null
  permutation_folds: number | null
  groups: MLGroupImportance[]
  features: MLFeatureImportance[]
  notes: string[]
}

export interface MLLocalExplanation {
  task: MLTaskKey
  symbol: string
  name: string
  as_of: string
  model: MLModelSummary
  prediction: number
  effect_on: string
  base_value: number
  base_raw: number
  output_raw: number
  groups: { key: string; label: string; shap: number; effect: number }[]
  features: {
    name: string
    description: string
    group: string
    value: number
    percentile: number
    shap: number
    effect: number
  }[]
  notes: string[]
}

export interface JobAccepted {
  task_id: string
}

export interface JobStatus {
  task_id: string
  state: string
  result: Record<string, unknown> | null
}

export interface AssistantStatus {
  available: boolean
  provider: string
  model: string
  message: string | null
  data_notice: string
}

export interface AskRequest {
  question: string
  conversation_id: string | null
  portfolio_id: string | null
}

export interface ToolUse {
  name: string
  title: string
  arguments: Record<string, unknown>
  ok: boolean
  summary: string
  data: Record<string, unknown>
  link: string | null
}

export interface AnswerDetails {
  /** false: the AI's wording failed the check and the tools' own sentences are shown. */
  verified: boolean
  numbers_checked: number
  unsupported: string[]
  tools: ToolUse[]
  sources: {
    number: number
    document_id: string
    title: string
    heading: string
    page: number | null
    text: string
    shared: boolean
  }[]
  model: string
}

export interface ChatMessage {
  id: number
  role: 'USER' | 'ASSISTANT'
  content: string
  created_at: string
  details: AnswerDetails | null
}

export interface ConversationSummary {
  id: string
  title: string
  portfolio_id: string | null
  updated_at: string
}

export interface Conversation extends ConversationSummary {
  messages: ChatMessage[]
}

export interface LibraryDocument {
  id: string
  title: string
  filename: string
  media_type: string
  size_bytes: number
  pages: number | null
  chunk_count: number
  created_at: string
  shared: boolean
}

export interface ApiTokenInfo {
  id: string
  name: string
  prefix: string
  created_at: string
  expires_at: string
  last_used_at: string | null
}

export interface ApiTokenCreated extends ApiTokenInfo {
  token: string
}

export interface ReportSection {
  key: string
  title: string
  included: boolean
  detail: string
  created_at: string | null
  /** The transactions changed after this run was saved. */
  outdated: boolean
  link: string
}

export interface ReportContents {
  portfolio_id: string
  portfolio_name: string
  sections: ReportSection[]
}

export interface DashboardPortfolio {
  id: string
  name: string
  transactions: number
  holdings: number
  total_value: string | null
  cash: string
  net_contributions: string
  total_pnl: string | null
  price_date: string | null
  benchmark_name: string | null
  since: string | null
  return_since_start: number | null
  benchmark_return: number | null
  trend: number[]
  var: {
    amount: string
    share: number
    confidence: number
    horizon_days: number
    created_at: string
    outdated: boolean
  } | null
  warnings: string[]
}

export interface Dashboard {
  totals: {
    total_value: string | null
    cash: string
    net_contributions: string
    total_pnl: string | null
    unvalued: string[]
  }
  portfolios: DashboardPortfolio[]
}
