import { type FormEvent, type ReactNode, useState } from 'react'
import { Link, useParams } from 'react-router'

import type { ApiError } from '../../api/client'
import { BacktestChart, FrontierChart } from '../../charts/OptimizationCharts'
import { Card } from '../../components/Card'
import { Segmented } from '../../components/Segmented'
import { Term } from '../../components/Term'
import type {
  OptimizationBacktest,
  OptimizationReport,
  OptimizationRequest,
  OptimizationUniverse,
  OptimizedPortfolio,
} from '../../types/api'
import { formatDate, formatDateTimeIST, formatINR } from '../../utils/format'
import { usePortfolio } from '../portfolio/usePortfolios'
import {
  useOptimization,
  useOptimizationRuns,
  useRunOptimization,
  useUniverse,
} from './useOptimization'

const WINDOWS = [
  { key: '252', label: '1 year' },
  { key: '504', label: '2 years' },
  { key: '756', label: '3 years' },
] as const

const pct = (v: number | null | undefined, digits = 1) =>
  v === null || v === undefined ? '—' : `${(v * 100).toFixed(digits)}%`
const num = (v: number | null | undefined, digits = 2) =>
  v === null || v === undefined ? '—' : v.toFixed(digits)
const signed = (v: number, digits = 1) =>
  `${v > 0 ? '+' : v < 0 ? '−' : ''}${(Math.abs(v) * 100).toFixed(digits)}%`
const money = (v: string | null | undefined) => (v ? formatINR(Number(v)) : '—')

/** A cap that is always possible and still spreads the money: 1.5 times an equal share. */
export function suggestedCap(stocks: number): number {
  if (stocks < 1) return 100
  return Math.min(100, Math.max(10, Math.ceil(150 / stocks / 5) * 5))
}

const HEAD = 'border-b border-slate-200 text-left text-xs text-slate-500'
const CELL = 'figure py-2 pr-3 text-right'

function Percent({
  label,
  value,
  onChange,
  placeholder,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  placeholder?: string
}) {
  return (
    <label className="text-xs text-slate-600">
      {label}
      <span className="mt-1 flex items-center gap-1">
        <input
          type="number"
          min={0}
          max={100}
          step="any"
          value={value}
          placeholder={placeholder}
          onChange={(event) => onChange(event.target.value)}
          className="figure block w-24 rounded-md border border-slate-300 px-2 py-1"
        />
        %
      </span>
    </label>
  )
}

function Settings({
  universe,
  pending,
  onRun,
}: {
  universe: OptimizationUniverse
  pending: boolean
  onRun: (body: OptimizationRequest) => void
}) {
  const [picked, setPicked] = useState<string[]>([])
  const [search, setSearch] = useState('')
  const [cap, setCap] = useState<string | null>(null) // null = follow the suggestion
  const [floor, setFloor] = useState('0')
  const [sector, setSector] = useState('')
  const [turnover, setTurnover] = useState('')
  const [cost, setCost] = useState('0.15')
  const [window, setWindow] = useState<(typeof WINDOWS)[number]['key']>('504')

  const count = universe.holdings.length + picked.length
  const capValue = cap ?? String(suggestedCap(count))
  const q = search.trim().toUpperCase()
  const shown = universe.candidates.filter(
    (c) =>
      !q ||
      c.symbol.toUpperCase().includes(q) ||
      c.name.toUpperCase().includes(q) ||
      (c.sector ?? '').toUpperCase().includes(q),
  )
  const toggle = (symbol: string) =>
    setPicked((now) => (now.includes(symbol) ? now.filter((s) => s !== symbol) : [...now, symbol]))
  const fraction = (text: string) => (text.trim() === '' ? null : Number(text) / 100)

  function submit(event: FormEvent) {
    event.preventDefault()
    onRun({
      symbols: picked,
      max_weight: fraction(capValue) ?? 1,
      min_weight: fraction(floor) ?? 0,
      max_sector: fraction(sector),
      max_turnover: fraction(turnover),
      cost_rate: fraction(cost) ?? 0,
      window_days: Number(window) as OptimizationRequest['window_days'],
    })
  }

  return (
    <form onSubmit={submit} aria-label="Optimiser settings" className="space-y-5">
      <div className="grid gap-6 lg:grid-cols-2">
        <div>
          <h3 className="text-sm font-medium text-slate-700">Your holdings (always included)</h3>
          <ul className="mt-2 flex flex-wrap gap-2 text-xs">
            {universe.holdings.map((h) => (
              <li key={h.symbol} className="rounded-full bg-slate-100 px-2.5 py-1 text-slate-800">
                {h.symbol} <span className="figure text-slate-500">{pct(h.weight)}</span>
              </li>
            ))}
            {picked.map((symbol) => (
              <li key={symbol}>
                <button
                  type="button"
                  aria-label={`Remove ${symbol}`}
                  onClick={() => toggle(symbol)}
                  className="rounded-full bg-brand-50 px-2.5 py-1 text-brand-700 hover:bg-brand-100"
                >
                  {symbol} ×
                </button>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-slate-500">
            {count} {count === 1 ? 'stock' : 'stocks'} to optimise. Weights are shares of the
            invested {money(universe.invested_value)}; cash ({money(universe.cash)}) is left alone.
          </p>
        </div>
        <fieldset>
          <legend className="text-sm font-medium text-slate-700">
            Other stocks to consider (optional)
          </legend>
          <input
            type="search"
            aria-label="Search stocks"
            placeholder="Search name, symbol or sector"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            className="mt-2 w-full rounded-md border border-slate-300 px-2 py-1 text-sm"
          />
          <ul className="mt-2 grid max-h-44 gap-x-4 overflow-y-auto text-xs sm:grid-cols-2">
            {shown.map((c) => (
              <li key={c.symbol}>
                <label className="flex items-center gap-2 py-0.5 text-slate-700">
                  <input
                    type="checkbox"
                    checked={picked.includes(c.symbol)}
                    onChange={() => toggle(c.symbol)}
                  />
                  <span className="truncate" title={`${c.name} · ${c.sector ?? 'Unclassified'}`}>
                    {c.symbol} <span className="text-slate-500">{c.sector}</span>
                  </span>
                </label>
              </li>
            ))}
            {shown.length === 0 && <li className="text-slate-500">No stock matches.</li>}
          </ul>
        </fieldset>
      </div>

      <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
        <Percent label="Most per stock" value={capValue} onChange={setCap} />
        <Percent label="Least per stock" value={floor} onChange={setFloor} />
        <Percent
          label="Most per sector"
          value={sector}
          onChange={setSector}
          placeholder="no limit"
        />
        <Percent
          label="Turnover limit"
          value={turnover}
          onChange={setTurnover}
          placeholder="no limit"
        />
        <Percent label="Cost per trade" value={cost} onChange={setCost} />
        <div className="text-xs text-slate-600">
          <p className="mb-1">Learn from</p>
          <Segmented label="Learn from" options={WINDOWS} value={window} onChange={setWindow} />
        </div>
        <button
          type="submit"
          disabled={pending || count < 2}
          className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-on-ink hover:bg-brand-700 focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:outline-none disabled:opacity-60"
        >
          {pending ? 'Optimising…' : 'Compare weightings'}
        </button>
      </div>
      <p className="text-xs text-slate-500">
        {count < 2
          ? 'Pick at least one more stock: there is nothing to balance with a single one.'
          : 'Turnover is the share of the portfolio that is replaced. The default cost covers securities transaction tax (0.1% on each side), stamp duty, charges and the spread. This page compares weightings; it never trades.'}
      </p>
    </form>
  )
}

/** The limits a run was made with, so that a stored run explains itself. */
function limitsText({ request }: OptimizationReport): string {
  const parts = [`at most ${pct(request.max_weight, 0)} per stock`]
  if (request.min_weight > 0) parts.push(`at least ${pct(request.min_weight)} per stock`)
  if (request.max_sector !== null) parts.push(`at most ${pct(request.max_sector, 0)} per sector`)
  if (request.max_turnover !== null) parts.push(`turnover up to ${pct(request.max_turnover, 0)}`)
  parts.push(`trading cost ${pct(request.cost_rate, 2)}`)
  return parts.join(', ')
}

function ComparisonTable({ report }: { report: OptimizationReport }) {
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full text-sm">
        <caption className="sr-only">Weightings compared on estimated risk and return</caption>
        <thead>
          <tr className={HEAD}>
            <th className="min-w-44 py-2 pr-3 font-medium">Weighting</th>
            <th className="py-2 pr-3 text-right font-medium">Est. volatility</th>
            <th className="py-2 pr-3 text-right font-medium">Expected return</th>
            <th className="py-2 pr-3 text-right font-medium">Est. Sharpe</th>
            <th className="py-2 pr-3 text-right font-medium">
              <Term definition="1 / the sum of squared weights. Ten stocks with 90% in one of them behave like little more than one stock.">
                Effective stocks
              </Term>
            </th>
            <th className="py-2 pr-3 text-right font-medium">Turnover</th>
            <th className="py-2 text-right font-medium">Trading cost</th>
          </tr>
        </thead>
        <tbody>
          {[report.current, ...report.portfolios].map((p) => (
            <tr key={p.method} className="border-b border-slate-100 align-top">
              <td className="py-2 pr-3">
                <span className="font-medium text-slate-900">{p.label}</span>
                <span className="block max-w-md text-xs text-slate-500">
                  {p.available ? p.description : p.reason}
                  {p.adjusted && ' Adjusted to fit your limits.'}
                </span>
              </td>
              <td className={CELL}>{pct(p.volatility)}</td>
              <td className={CELL}>{pct(p.expected_return)}</td>
              <td className={CELL}>{num(p.sharpe)}</td>
              <td className={CELL}>{num(p.effective_holdings, 1)}</td>
              <td className={CELL}>{pct(p.turnover)}</td>
              <td className="figure py-2 text-right">{money(p.cost_amount)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function BacktestCard({ backtest }: { backtest: OptimizationBacktest }) {
  if (!backtest.available) {
    return (
      <Card title="Did these methods work on unseen data?">
        <p role="status" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
          Not tested. {backtest.reason}
        </p>
      </Card>
    )
  }
  const relaxed = backtest.strategies.filter((s) => s.relaxed_turnover > 0)
  const fallbacks = backtest.strategies.filter((s) => s.fallbacks > 0)
  return (
    <Card title="Did these methods work on unseen data?">
      <p className="mb-3 text-sm text-slate-600">
        Each method was re-run every quarter ({backtest.rebalances} times,{' '}
        {backtest.start && formatDate(backtest.start)} – {backtest.end && formatDate(backtest.end)})
        using only prices from before that quarter, paying for its trades. <strong>Promised</strong>{' '}
        is what the optimiser estimated each time; <strong>delivered</strong> is what happened next.
      </p>
      <BacktestChart backtest={backtest} />
      <div className="relative mt-4 overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">Walk-forward results after trading costs</caption>
          <thead>
            <tr className={HEAD}>
              <th className="py-2 pr-3 font-medium">Method</th>
              <th className="py-2 pr-3 text-right font-medium">Return a year</th>
              <th className="py-2 pr-3 text-right font-medium">Promised</th>
              <th className="py-2 pr-3 text-right font-medium">Volatility</th>
              <th className="py-2 pr-3 text-right font-medium">Promised</th>
              <th className="py-2 pr-3 text-right font-medium">
                <Term definition="Sharpe ratio with the standard error of each method on its own. Methods holding the same stocks rise and fall together, so the gap between two of them is known somewhat better than these errors suggest. A small gap can still be luck.">
                  Sharpe ± error
                </Term>
              </th>
              <th className="py-2 pr-3 text-right font-medium">Worst fall</th>
              <th className="py-2 pr-3 text-right font-medium">Turnover a quarter</th>
              <th className="py-2 text-right font-medium">Costs paid</th>
            </tr>
          </thead>
          <tbody>
            {backtest.strategies.map((s) => (
              <tr key={s.method} className="border-b border-slate-100">
                <td className="py-2 pr-3 text-slate-900">{s.label}</td>
                <td className={CELL}>{pct(s.annual_return)}</td>
                <td className={`${CELL} text-slate-500`}>{pct(s.promised_return)}</td>
                <td className={CELL}>{pct(s.volatility)}</td>
                <td className={`${CELL} text-slate-500`}>{pct(s.promised_volatility)}</td>
                <td className={CELL}>
                  {num(s.sharpe)}
                  {s.sharpe_error !== null && (
                    <span className="text-slate-500"> ± {num(s.sharpe_error)}</span>
                  )}
                </td>
                <td className={CELL}>{pct(s.max_drawdown)}</td>
                <td className={CELL}>{pct(s.average_turnover)}</td>
                <td className="figure py-2 text-right">{pct(s.total_cost, 2)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {(relaxed.length > 0 || fallbacks.length > 0) && (
        <ul className="mt-3 list-disc space-y-1 pl-5 text-xs text-slate-600">
          {relaxed.map((s) => (
            <li key={s.method}>
              {s.label}: in {s.relaxed_turnover} of {backtest.rebalances} quarters, price moves had
              pushed the weights past a cap, and fixing that took more trading than the turnover
              limit.
            </li>
          ))}
          {fallbacks.map((s) => (
            <li key={`${s.method}-fallback`}>
              {s.label}: in {s.fallbacks} of {backtest.rebalances} quarters nothing was expected to
              beat the risk-free rate, so minimum variance was used.
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

function WeightsCard({ report }: { report: OptimizationReport }) {
  const available = report.portfolios.filter((p) => p.available)
  const [chosen, setChosen] = useState('MIN_VARIANCE')
  const portfolio: OptimizedPortfolio | undefined =
    available.find((p) => p.method === chosen) ?? available[0]
  if (!portfolio) return null
  const position = new Map(portfolio.positions.map((p) => [p.symbol, p]))
  const rows = report.assets
    .map((asset) => ({ asset, p: position.get(asset.symbol) }))
    .sort((a, b) => (b.p?.weight ?? 0) - (a.p?.weight ?? 0))
  const widest = Math.max(...rows.map((r) => Math.max(r.p?.weight ?? 0, r.asset.current_weight)))
  const bar = (value: number, shade: string) => (
    <div className="h-1.5 rounded-full bg-slate-100" aria-hidden>
      <div
        className="h-1.5 rounded-full"
        style={{ width: `${widest > 0 ? (value / widest) * 100 : 0}%`, background: shade }}
      />
    </div>
  )
  return (
    <Card
      title="Weights stock by stock"
      aside={
        <Segmented
          label="Weighting shown"
          options={available.map((p) => ({ key: p.method, label: p.label }))}
          value={portfolio.method}
          onChange={setChosen}
        />
      }
    >
      <div className="relative overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">{portfolio.label} weights against today&apos;s</caption>
          <thead>
            <tr className={HEAD}>
              <th className="py-2 pr-3 font-medium">Stock</th>
              <th className="py-2 pr-3 font-medium">Today (grey) and {portfolio.label} (blue)</th>
              <th className="py-2 pr-3 text-right font-medium">Today</th>
              <th className="py-2 pr-3 text-right font-medium">New weight</th>
              <th className="py-2 pr-3 text-right font-medium">Difference</th>
              <th className="py-2 pr-3 text-right font-medium">In rupees</th>
              <th className="py-2 text-right font-medium">Share of risk</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ asset, p }) => (
              <tr key={asset.symbol} className="border-b border-slate-100">
                <td className="py-2 pr-3">
                  <span className="text-slate-900">{asset.symbol}</span>
                  <span className="block text-xs text-slate-500">
                    {asset.sector ?? 'Unclassified'}
                    {!asset.held && ' · not held'}
                  </span>
                </td>
                <td className="w-1/4 space-y-1 py-2 pr-3">
                  {bar(asset.current_weight, 'var(--chart-context)')}
                  {bar(p?.weight ?? 0, 'var(--chart-blue)')}
                </td>
                <td className={CELL}>{pct(asset.current_weight)}</td>
                <td className={`${CELL} font-medium text-slate-900`}>{pct(p?.weight)}</td>
                <td className={CELL}>{signed(p?.change ?? 0)}</td>
                <td className={CELL}>{money(p?.trade_amount)}</td>
                <td className="figure py-2 text-right">{pct(p?.risk_share)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-slate-500">
        A hypothetical difference from today&apos;s holdings, not an instruction to trade. Whole
        shares and capital-gains tax are ignored.
      </p>
    </Card>
  )
}

function EstimatesCard({ report }: { report: OptimizationReport }) {
  return (
    <Card title="What the optimiser was told">
      <p className="text-sm text-slate-600">
        Estimated from {report.observations} trading days ({formatDate(report.data_start)} –{' '}
        {formatDate(report.data_end)}). Averages were pulled {pct(report.mean_shrinkage, 0)} of the
        way to the group&apos;s average, because history says so little about them: look at the ±
        column.
      </p>
      <div className="relative mt-3 overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">Estimated return and volatility of each stock</caption>
          <thead>
            <tr className={HEAD}>
              <th className="py-2 pr-3 font-medium">Stock</th>
              <th className="py-2 pr-3 text-right font-medium">Past average a year</th>
              <th className="py-2 pr-3 text-right font-medium">± standard error</th>
              <th className="py-2 pr-3 text-right font-medium">Expected return used</th>
              <th className="py-2 text-right font-medium">Volatility</th>
            </tr>
          </thead>
          <tbody>
            {report.assets.map((a) => (
              <tr key={a.symbol} className="border-b border-slate-100">
                <td className="py-1.5 pr-3 text-slate-900">{a.symbol}</td>
                <td className={CELL}>{pct(a.sample_return)}</td>
                <td className={CELL}>± {pct(a.return_error)}</td>
                <td className={`${CELL} font-medium text-slate-900`}>{pct(a.expected_return)}</td>
                <td className="figure py-1.5 text-right">{pct(a.volatility)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}

function History({
  portfolioId,
  shown,
  onOpen,
}: {
  portfolioId: string
  shown: string | undefined
  onOpen: (runGroup: string) => void
}) {
  const runs = useOptimizationRuns(portfolioId)
  if (!runs.data || runs.data.length === 0) return null
  return (
    <Card title="Stored runs">
      <ul className="divide-y divide-slate-100 text-sm">
        {runs.data.map((run) => (
          <li key={run.run_group} className="flex items-center justify-between gap-3 py-2">
            <span>
              <span className="text-slate-900">{run.headline}</span>
              <span className="block text-xs text-slate-500">
                {formatDateTimeIST(run.created_at)}
              </span>
            </span>
            {run.run_group === shown ? (
              <span className="text-xs text-slate-500">Shown</span>
            ) : (
              <button
                type="button"
                onClick={() => onOpen(run.run_group)}
                className="rounded-md border border-slate-300 bg-surface px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Open
              </button>
            )}
          </li>
        ))}
      </ul>
    </Card>
  )
}

function ErrorPanel({ children }: { children: ReactNode }) {
  return (
    <div
      role="alert"
      className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900"
    >
      {children}
    </div>
  )
}

function Report({ report }: { report: OptimizationReport }) {
  return (
    <>
      {report.warnings.length > 0 && (
        <ul
          role="note"
          className="space-y-1 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900"
        >
          {report.warnings.map((w) => (
            <li key={w}>
              <span aria-hidden>⚠ </span>
              {w}
            </li>
          ))}
        </ul>
      )}
      <Card title="Weightings compared">
        <p className="mb-2 text-sm text-slate-600">Limits: {limitsText(report)}.</p>
        <ComparisonTable report={report} />
        <p className="mt-2 text-xs text-slate-500">
          Estimates from the past {report.observations} trading days, risk-free rate{' '}
          {pct(report.risk_free_rate)}. An optimiser always looks good here; the next section shows
          whether that held up.
        </p>
      </Card>
      <BacktestCard backtest={report.backtest} />
      <WeightsCard report={report} />
      <Card title="Risk and expected return">
        <FrontierChart report={report} />
        <p className="mt-2 text-xs text-slate-500">
          The line holds the least risky combination for each expected return within your limits.
          Its height depends on return estimates that are mostly noise; its left end (minimum
          variance) depends only on risk, which is far easier to estimate.
        </p>
      </Card>
      <EstimatesCard report={report} />
    </>
  )
}

export function OptimizationPage() {
  const { portfolioId = '' } = useParams()
  const portfolio = usePortfolio(portfolioId)
  const universe = useUniverse(portfolioId)
  const [opened, setOpened] = useState<string | null>(null)
  const stored = useOptimization(portfolioId, opened)
  const run = useRunOptimization(portfolioId)
  const report = stored.data

  if (portfolio.isError) {
    return (
      <p role="alert" className="py-12 text-center text-slate-700">
        {portfolio.error.message}
      </p>
    )
  }
  return (
    <div className="space-y-6">
      <header>
        <Link to={`/portfolios/${portfolioId}`} className="text-xs text-slate-500 hover:underline">
          ← {portfolio.data?.name ?? 'Portfolio'}
        </Link>
        <h1 className="mt-1 text-2xl font-semibold text-slate-900">Optimise</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          How else could the same money be spread over these stocks, and would it have helped?
        </p>
        {report && (
          <p className="mt-1 text-sm text-slate-500">
            Holdings as of {formatDate(report.as_of)} · {report.assets.length} stocks · prices:{' '}
            {report.price_source} · run {formatDateTimeIST(report.created_at)}
          </p>
        )}
      </header>

      <Card title="Stocks and limits">
        {universe.isPending && <p className="text-sm text-slate-500">Loading…</p>}
        {universe.isError && (
          <p role="alert" className="text-sm text-rose-800">
            {universe.error.message}
          </p>
        )}
        {universe.data && (
          <Settings
            universe={universe.data}
            pending={run.isPending}
            onRun={(body) => run.mutate(body, { onSuccess: () => setOpened(null) })}
          />
        )}
      </Card>

      {run.isError && <ErrorPanel>{run.error.message}</ErrorPanel>}
      {stored.isPending && <p className="text-sm text-slate-500">Loading the last run…</p>}
      {stored.isError && <ErrorPanel>{(stored.error as ApiError).message}</ErrorPanel>}
      {report === null && !run.isPending && (
        <div className="rounded-xl border border-dashed border-slate-300 bg-surface p-8 text-center text-sm text-slate-600">
          No comparison yet. Choose stocks and limits above, then run one.
        </div>
      )}
      {report && <Report key={report.run_group} report={report} />}
      <History portfolioId={portfolioId} shown={report?.run_group} onOpen={setOpened} />
      {report && (
        <Card title="Assumptions and limitations">
          <ul className="list-disc space-y-1 pl-5 text-xs text-slate-600">
            {[...report.assumptions, ...report.limitations].map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  )
}
