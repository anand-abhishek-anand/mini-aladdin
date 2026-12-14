import { type FormEvent, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router'

import {
  CumulativeReturnChart,
  DrawdownChart,
  RollingChart,
  ValueChart,
} from '../../charts/PerformanceCharts'
import { Card } from '../../components/Card'
import { Segmented } from '../../components/Segmented'
import type {
  AllocationSlice,
  CorrelationReport,
  Metric,
  PerformanceReport,
  PeriodReturn,
} from '../../types/api'
import { formatDate, formatINR, formatPercent, isoDaysBefore } from '../../utils/format'
import { usePortfolio } from '../portfolio/usePortfolios'
import { useCorrelation, usePerformance } from './useAnalytics'

const RANGES = [
  { key: '3M', label: '3M', days: 92 },
  { key: '6M', label: '6M', days: 183 },
  { key: '1Y', label: '1Y', days: 365 },
  { key: '3Y', label: '3Y', days: 3 * 365 },
  { key: 'ALL', label: 'All', days: null },
] as const
type RangeKey = (typeof RANGES)[number]['key']

const todayIso = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })

// Spreads are not "gains": show them without a + sign.
const UNSIGNED = new Set(['volatility', 'downside_deviation', 'tracking_error'])
const HEADLINE = [
  'twr',
  'mwrr',
  'cagr',
  'benchmark_return',
  'volatility',
  'sharpe',
  'max_drawdown',
  'beta',
]

export function formatMetric(metric: Pick<Metric, 'key' | 'kind' | 'value'>): string {
  if (metric.value === null) return '—'
  if (metric.kind === 'ratio') return metric.value.toFixed(2)
  if (UNSIGNED.has(metric.key)) return `${(metric.value * 100).toFixed(2)}%`
  return formatPercent(metric.value)
}

function tone(value: number | null): string {
  if (value === null || value === 0) return 'text-slate-900'
  return value > 0 ? 'text-emerald-700' : 'text-rose-700'
}

function MetricTile({ metric }: { metric: Metric }) {
  const signed = metric.kind === 'percent' && !UNSIGNED.has(metric.key)
  return (
    <div className="rounded-xl border border-slate-200 bg-surface p-4 shadow-sm">
      <p className="text-xs text-slate-500">
        {metric.label}
        {metric.annualised && <span className="text-slate-400"> · p.a.</span>}
      </p>
      <p
        className={`figure mt-1 text-lg font-semibold ${signed ? tone(metric.value) : 'text-slate-900'}`}
      >
        {formatMetric(metric)}
      </p>
      {metric.unavailable_reason ? (
        <p className="mt-0.5 text-xs text-slate-500">{metric.unavailable_reason}</p>
      ) : (
        <p className="mt-0.5 text-xs text-slate-400">{metric.description}</p>
      )}
    </div>
  )
}

function MoneyLine({ report }: { report: PerformanceReport }) {
  const items: [string, string | null][] = [
    ['Value at start', report.start_value],
    ['Net deposits in window', report.net_external_flows],
    ['Value at end', report.end_value],
    ['Gain from investments', report.investment_gain],
  ]
  return (
    <dl className="grid grid-cols-2 gap-3 rounded-xl border border-slate-200 bg-surface p-4 text-sm shadow-sm md:grid-cols-4">
      {items.map(([label, value]) => (
        <div key={label}>
          <dt className="text-xs text-slate-500">{label}</dt>
          <dd className="figure font-medium text-slate-900">
            {value !== null ? formatINR(Number(value)) : '—'}
          </dd>
        </div>
      ))}
    </dl>
  )
}

function MetricsTable({ metrics }: { metrics: Metric[] }) {
  return (
    <table className="w-full text-left text-sm">
      <thead className="text-xs text-slate-500">
        <tr>
          <th scope="col" className="py-1 pr-3 font-medium">
            Metric
          </th>
          <th scope="col" className="py-1 pr-3 text-right font-medium">
            Value
          </th>
          <th scope="col" className="py-1 font-medium">
            Meaning
          </th>
        </tr>
      </thead>
      <tbody>
        {metrics.map((m) => (
          <tr key={m.key} className="border-t border-slate-100 align-top">
            <th scope="row" className="py-1.5 pr-3 font-medium text-slate-800">
              {m.label}
              {m.annualised && <span className="font-normal text-slate-400"> (p.a.)</span>}
            </th>
            <td className="figure py-1.5 pr-3 text-right text-slate-900">{formatMetric(m)}</td>
            <td className="py-1.5 text-xs text-slate-600">
              {m.description}
              {m.unavailable_reason && (
                <span className="mt-0.5 block text-amber-800">
                  Not shown: {m.unavailable_reason}
                </span>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function PeriodTable({ rows, caption }: { rows: PeriodReturn[]; caption: string }) {
  if (rows.length === 0) return null
  return (
    <table className="w-full text-left text-sm">
      <caption className="mb-2 text-left text-sm font-medium text-slate-700">{caption}</caption>
      <thead className="text-xs text-slate-500">
        <tr>
          {['Period', 'Portfolio', 'Benchmark', 'Difference'].map((h, i) => (
            <th key={h} scope="col" className={`py-1 pr-3 font-medium ${i ? 'text-right' : ''}`}>
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody className="figure">
        {[...rows].reverse().map((row) => (
          <tr key={row.period} className="border-t border-slate-100">
            <th scope="row" className="py-1 pr-3 font-normal text-slate-700">
              {row.period}
              {row.partial && (
                <span className="ml-1 text-xs text-slate-400" title={`${row.start} to ${row.end}`}>
                  (partial)
                </span>
              )}
            </th>
            <td className={`py-1 pr-3 text-right ${tone(row.portfolio)}`}>
              {formatPercent(row.portfolio)}
            </td>
            <td className="py-1 pr-3 text-right text-slate-700">
              {row.benchmark !== null ? formatPercent(row.benchmark) : '—'}
            </td>
            <td className="py-1 pr-3 text-right text-slate-700">
              {row.benchmark !== null ? formatPercent(row.portfolio - row.benchmark) : '—'}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function ContributionTable({ report }: { report: PerformanceReport }) {
  if (report.contributions.length === 0) return null
  return (
    <>
      <table className="w-full text-left text-sm">
        <thead className="text-xs text-slate-500">
          <tr>
            <th scope="col" className="py-1 pr-3 font-medium">
              Holding
            </th>
            <th scope="col" className="py-1 pr-3 text-right font-medium">
              Gain (₹)
            </th>
            <th scope="col" className="py-1 text-right font-medium">
              Contribution to return
            </th>
          </tr>
        </thead>
        <tbody className="figure">
          {report.contributions.map((c) => (
            <tr key={c.symbol} className="border-t border-slate-100">
              <th scope="row" className="py-1 pr-3 font-normal">
                <span className="font-mono text-xs text-slate-900">{c.symbol}</span>
                <span className="ml-2 font-sans text-xs text-slate-500">{c.sector ?? ''}</span>
              </th>
              <td className={`py-1 pr-3 text-right ${tone(Number(c.pnl))}`}>
                {formatINR(Number(c.pnl))}
              </td>
              <td className={`py-1 text-right ${tone(c.contribution)}`}>
                {formatPercent(c.contribution)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {report.contribution_residual !== null && (
        <p className="mt-2 text-xs text-slate-500">
          Contributions are summed daily (each day&apos;s gain ÷ that day&apos;s capital). Their sum
          differs from the compounded time-weighted return by{' '}
          <span className="figure">{formatPercent(report.contribution_residual)}</span>: the
          compounding effect, which belongs to no single holding. Because each day is weighed by
          that day&apos;s capital, a holding can lose rupees overall yet contribute positively (its
          gains came when the portfolio was smaller than when it lost), or the reverse.
        </p>
      )}
    </>
  )
}

function AllocationBars({ title, slices }: { title: string; slices: AllocationSlice[] }) {
  return (
    <div>
      <h3 className="mb-2 text-sm font-medium text-slate-700">{title}</h3>
      <ul className="space-y-1.5">
        {slices.map((s) => (
          <li key={s.label} className="text-xs">
            <div className="flex justify-between gap-2 text-slate-700">
              <span className="truncate">{s.label}</span>
              <span className="figure text-slate-900">{(s.weight * 100).toFixed(1)}%</span>
            </div>
            <div className="mt-0.5 h-1.5 rounded-full bg-slate-100" aria-hidden>
              <div
                className="h-1.5 rounded-full bg-(--chart-blue)"
                style={{ width: `${Math.max(0, Math.min(1, s.weight)) * 100}%` }}
              />
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** Diverging blue (+1) ↔ gray (0) ↔ red (−1). The number is always printed in the cell. */
function correlationColour(value: number): string {
  const pole = value >= 0 ? 'var(--chart-heat-up)' : 'var(--chart-heat-down)'
  const share = Math.round(Math.min(1, Math.abs(value)) * 100)
  return `color-mix(in srgb, ${pole} ${share}%, var(--chart-neutral))`
}

function CorrelationMatrix({ report }: { report: CorrelationReport }) {
  return (
    <div className="relative overflow-x-auto">
      <table className="text-xs">
        <caption className="mb-2 text-left text-xs text-slate-500">
          Daily returns, {report.start && formatDate(report.start)} –{' '}
          {report.end && formatDate(report.end)} ({report.observations} days).
        </caption>
        <thead>
          <tr>
            <td />
            {report.symbols.map((s) => (
              <th key={s} scope="col" className="px-1 pb-1 font-mono font-medium text-slate-600">
                {s.replace(/\.(NS|BO)$/, '')}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="figure">
          {report.symbols.map((row, i) => (
            <tr key={row}>
              <th scope="row" className="pr-2 text-right font-mono font-medium text-slate-600">
                {row.replace(/\.(NS|BO)$/, '')}
              </th>
              {report.correlation[i]?.map((value, j) => (
                <td
                  key={report.symbols[j]}
                  className="h-9 w-14 border-2 border-surface text-center"
                  style={{
                    background: correlationColour(value),
                    color: Math.abs(value) > 0.55 ? 'white' : 'var(--chart-ink)',
                  }}
                >
                  {value.toFixed(2)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {report.excluded.length > 0 && (
        <p className="mt-2 text-xs text-slate-500">
          Not enough price history: {report.excluded.join(', ')}.
        </p>
      )}
    </div>
  )
}

function CorrelationCard({ portfolioId }: { portfolioId: string }) {
  const correlation = useCorrelation(portfolioId)
  return (
    <Card title="Correlation of holdings">
      {correlation.isPending && <p className="text-sm text-slate-500">Loading…</p>}
      {correlation.isError && <p className="text-sm text-slate-600">{correlation.error.message}</p>}
      {correlation.data && <CorrelationMatrix report={correlation.data} />}
      <p className="mt-3 text-xs text-slate-500">
        +1: always move together · 0: unrelated · −1: move opposite. Low correlations are what make
        diversification work, and they tend to rise in a crash.
      </p>
    </Card>
  )
}

function RiskFreeForm({
  value,
  onApply,
}: {
  value: number
  onApply: (v: number | undefined) => void
}) {
  const [text, setText] = useState('')
  function submit(event: FormEvent) {
    event.preventDefault()
    const parsed = Number(text)
    onApply(text.trim() === '' || !Number.isFinite(parsed) ? undefined : parsed / 100)
  }
  return (
    <form onSubmit={submit} className="flex items-end gap-2 text-xs" aria-label="Risk-free rate">
      <label className="text-slate-600">
        Risk-free rate (% p.a.)
        <input
          inputMode="decimal"
          pattern="-?[0-9]*[.]?[0-9]*"
          value={text}
          placeholder={(value * 100).toFixed(2)}
          onChange={(event) => setText(event.target.value)}
          className="figure mt-0.5 block w-24 rounded-md border border-slate-300 px-2 py-1"
        />
      </label>
      <button
        type="submit"
        className="rounded-md border border-slate-300 bg-surface px-2 py-1 font-medium text-slate-700 hover:bg-slate-50"
      >
        Apply
      </button>
    </form>
  )
}

function EmptyState({ message, code }: { message: string; code: string }) {
  const needsPrices = code === 'NO_PRICE_HISTORY' || code === 'NO_DATA_IN_WINDOW'
  return (
    <div className="rounded-xl border border-dashed border-slate-300 bg-surface p-8 text-center text-sm text-slate-600">
      <p role="alert">{message}</p>
      {needsPrices && (
        <Link to="/market" className="mt-3 inline-block text-brand-600 hover:underline">
          Go to Market data to sync prices
        </Link>
      )}
    </div>
  )
}

export function PerformancePage() {
  const { portfolioId = '' } = useParams()
  const portfolio = usePortfolio(portfolioId)
  const [range, setRange] = useState<RangeKey>('ALL')
  const [riskFreeRate, setRiskFreeRate] = useState<number | undefined>()
  const params = useMemo(() => {
    const days = RANGES.find((r) => r.key === range)?.days ?? null
    return {
      start: days === null ? undefined : isoDaysBefore(todayIso(), days),
      riskFreeRate,
    }
  }, [range, riskFreeRate])
  const performance = usePerformance(portfolioId, params)
  const report = performance.data

  if (portfolio.isError) {
    return (
      <p role="alert" className="py-12 text-center text-slate-700">
        {portfolio.error.message}
      </p>
    )
  }

  const metrics = new Map(report?.metrics.map((m) => [m.key, m]))
  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <Link
            to={`/portfolios/${portfolioId}`}
            className="text-xs text-slate-500 hover:underline"
          >
            ← {portfolio.data?.name ?? 'Portfolio'}
          </Link>
          <h1 className="mt-1 text-2xl font-semibold text-slate-900">Performance</h1>
          {report && (
            <p className="mt-1 text-sm text-slate-500">
              {formatDate(report.start)} – {formatDate(report.end)} · {report.observations} daily
              returns · {report.benchmark_name ? `vs ${report.benchmark_name}` : 'no benchmark'} ·{' '}
              prices: {report.price_source}
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-end gap-4">
          <Segmented label="Window" options={RANGES} value={range} onChange={setRange} />
          <RiskFreeForm
            value={report?.assumptions.risk_free_rate_annual ?? 0.065}
            onApply={setRiskFreeRate}
          />
        </div>
      </header>

      {performance.isPending && (
        <p className="animate-pulse text-sm text-slate-500">Valuing the portfolio day by day…</p>
      )}
      {performance.isError && (
        <EmptyState message={performance.error.message} code={performance.error.code} />
      )}

      {report && (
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

          <section aria-label="Key metrics" className="grid grid-cols-2 gap-3 xl:grid-cols-4">
            {HEADLINE.map((key) => {
              const m = metrics.get(key)
              return m ? <MetricTile key={key} metric={m} /> : null
            })}
          </section>
          <MoneyLine report={report} />

          <Card title="Growth vs benchmark">
            <CumulativeReturnChart series={report.series} benchmarkLabel={report.benchmark_name} />
          </Card>

          <div className="grid gap-6 xl:grid-cols-2">
            <Card title="Value and money put in">
              <ValueChart series={report.series} />
            </Card>
            <Card title="Drawdown">
              <DrawdownChart series={report.series} />
              {report.max_drawdown && report.max_drawdown.depth < 0 && (
                <p className="mt-2 text-xs text-slate-600">
                  Worst: <span className="figure">{formatPercent(report.max_drawdown.depth)}</span>{' '}
                  {report.max_drawdown.peak && (
                    <>from the high of {formatDate(report.max_drawdown.peak)} </>
                  )}
                  to {formatDate(report.max_drawdown.trough)},{' '}
                  {report.max_drawdown.recovered
                    ? `recovered on ${formatDate(report.max_drawdown.recovered)}`
                    : 'not yet recovered'}
                  .
                </p>
              )}
            </Card>
          </div>

          <Card title="Rolling risk">
            <div className="grid gap-6 xl:grid-cols-2">
              <RollingChart
                series={report.series}
                field="rolling_volatility"
                label="Rolling volatility (annualised)"
                format={(v) => `${(v * 100).toFixed(1)}%`}
                window={report.assumptions.rolling_window}
              />
              <RollingChart
                series={report.series}
                field="rolling_sharpe"
                label="Rolling Sharpe ratio"
                format={(v) => v.toFixed(2)}
                window={report.assumptions.rolling_window}
              />
            </div>
          </Card>

          <div className="grid gap-6 xl:grid-cols-2">
            <Card title="All metrics">
              <div className="relative overflow-x-auto">
                <MetricsTable metrics={report.metrics} />
              </div>
            </Card>
            <Card title="Returns by period">
              <div className="relative space-y-6 overflow-x-auto">
                <PeriodTable rows={report.annual_returns} caption="Calendar years" />
                <PeriodTable rows={report.monthly_returns} caption="Months" />
              </div>
            </Card>
          </div>

          <div className="grid gap-6 xl:grid-cols-2">
            <Card title="What drove the return">
              <div className="relative overflow-x-auto">
                <ContributionTable report={report} />
              </div>
            </Card>
            {report.allocation && (
              <Card title={`Allocation on ${formatDate(report.allocation.as_of)}`}>
                <div className="grid gap-6 sm:grid-cols-3">
                  <AllocationBars title="Asset class" slices={report.allocation.by_asset_class} />
                  <AllocationBars title="Sector" slices={report.allocation.by_sector} />
                  <AllocationBars title="Holding" slices={report.allocation.by_holding} />
                </div>
              </Card>
            )}
          </div>

          <CorrelationCard portfolioId={portfolioId} />

          <Card title="Method and assumptions">
            <dl className="mb-3 grid grid-cols-2 gap-2 text-xs md:grid-cols-4">
              <div>
                <dt className="text-slate-500">Risk-free rate</dt>
                <dd className="figure text-slate-900">
                  {(report.assumptions.risk_free_rate_annual * 100).toFixed(2)}% p.a.
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Trading days per year</dt>
                <dd className="figure text-slate-900">{report.assumptions.periods_per_year}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Minimum observations</dt>
                <dd className="figure text-slate-900">{report.assumptions.min_observations}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Calendar</dt>
                <dd className="text-slate-900">{report.assumptions.calendar}</dd>
              </div>
            </dl>
            <ul className="list-disc space-y-1 pl-5 text-xs text-slate-600">
              {report.assumptions.notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
            <p className="mt-3 text-xs text-slate-500">
              Past performance does not predict future returns. Educational tool, not investment
              advice.
            </p>
          </Card>
        </>
      )}
    </div>
  )
}
