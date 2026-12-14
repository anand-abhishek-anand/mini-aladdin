import {
  Area,
  AreaChart,
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import type { SeriesPoint } from '../types/api'
import {
  formatDate,
  formatIndianCompact,
  formatINR,
  formatNumber,
  formatPercent,
} from '../utils/format'

// Categorical slots 1 and 2 of the validated palette. Orange is under 3:1 on white, so it
// always ships with a legend + direct label and the monthly table as a text alternative.
export const PORTFOLIO = 'var(--chart-blue)'
export const BENCHMARK = 'var(--chart-orange)'
const CONTRIBUTIONS = 'var(--chart-context)' // neutral: context, not a series to compare
const DRAWDOWN = 'var(--chart-red)'
const GRID = 'var(--chart-grid)'
const AXIS_INK = 'var(--chart-axis)'
const SYNC_ID = 'performance'

/** Month-year ticks for long windows; day-month when the window is only a few months. */
function dateTick(series: SeriesPoint[]): (iso: string) => string {
  const first = series[0]?.date
  const last = series[series.length - 1]?.date
  const days =
    first && last ? (Date.parse(`${last}T00:00:00Z`) - Date.parse(`${first}T00:00:00Z`)) / 864e5 : 0
  const options: Intl.DateTimeFormatOptions =
    days > 120
      ? { month: 'short', year: '2-digit', timeZone: 'UTC' }
      : { day: '2-digit', month: 'short', timeZone: 'UTC' }
  return (iso) => new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-IN', options)
}

/** Percent ticks with enough decimals to tell neighbouring ticks apart. */
function percentTick(values: (number | null)[]): (v: number) => string {
  const finite = values.filter((v): v is number => v !== null && Number.isFinite(v))
  const span = finite.length ? Math.max(...finite) - Math.min(...finite) : 1
  const digits = span >= 0.2 ? 0 : span >= 0.02 ? 1 : 2
  return (v) => `${(v * 100).toFixed(digits)}%`
}

/** Lakh/crore ticks, or whole rupees when the values barely move (₹2.00 L on every tick). */
function moneyTick(values: (number | null)[]): (v: number) => string {
  const finite = values.filter((v): v is number => v !== null && Number.isFinite(v))
  const max = finite.length ? Math.max(...finite.map(Math.abs)) : 0
  const span = finite.length ? Math.max(...finite) - Math.min(...finite) : 0
  if (max > 0 && span / max < 0.02) return (v) => `₹${formatNumber(Math.round(v))}`
  return (v) => `₹${formatIndianCompact(v)}`
}

const axisProps = {
  tick: { fill: AXIS_INK, fontSize: 11 },
  tickLine: false,
} as const

interface Row {
  date: string
  [key: string]: number | string | null
}

function TooltipBox({
  active,
  label,
  rows,
}: {
  active?: boolean
  label?: string
  rows: { name: string; color: string; value: string }[]
}) {
  if (!active || !label) return null
  return (
    <div className="rounded-lg border border-slate-200 bg-surface px-3 py-2 text-xs shadow-md">
      <p className="mb-1 font-medium text-slate-900">{formatDate(label)}</p>
      <dl className="figure grid grid-cols-[auto_auto] gap-x-4 gap-y-0.5 text-slate-600">
        {rows.map((row) => (
          <div key={row.name} className="contents">
            <dt className="flex items-center gap-1.5">
              <span aria-hidden className="h-0.5 w-3 rounded" style={{ background: row.color }} />
              {row.name}
            </dt>
            <dd className="text-right font-medium text-slate-900">{row.value}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

function Legend({ items }: { items: { name: string; color: string; dashed?: boolean }[] }) {
  return (
    <ul className="mb-2 flex flex-wrap gap-4 text-xs text-slate-600" aria-label="Legend">
      {items.map((item) => (
        <li key={item.name} className="flex items-center gap-1.5">
          <svg width="16" height="4" aria-hidden>
            <line
              x1="0"
              y1="2"
              x2="16"
              y2="2"
              stroke={item.color}
              strokeWidth="2"
              strokeDasharray={item.dashed ? '4 2' : undefined}
            />
          </svg>
          {item.name}
        </li>
      ))}
    </ul>
  )
}

const num = (v: unknown): number | null => (typeof v === 'number' ? v : null)

/** Time-weighted growth of the portfolio vs the benchmark, both from 0% at the window start. */
export function CumulativeReturnChart({
  series,
  benchmarkLabel,
}: {
  series: SeriesPoint[]
  benchmarkLabel: string | null
}) {
  const data: Row[] = series.map((p) => ({
    date: p.date,
    portfolio: p.cumulative_return,
    benchmark: p.benchmark_cumulative_return,
  }))
  const hasBenchmark = benchmarkLabel !== null && data.some((d) => d.benchmark !== null)
  return (
    <figure aria-label="Cumulative return chart">
      <Legend
        items={[
          { name: 'Portfolio (time-weighted)', color: PORTFOLIO },
          ...(hasBenchmark ? [{ name: benchmarkLabel ?? '', color: BENCHMARK, dashed: true }] : []),
        ]}
      />
      <div className="h-72">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} syncId={SYNC_ID} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke={GRID} />
            <XAxis dataKey="date" tickFormatter={dateTick(series)} minTickGap={48} {...axisProps} />
            <YAxis
              tickFormatter={percentTick(data.flatMap((d) => [num(d.portfolio), num(d.benchmark)]))}
              width={52}
              axisLine={false}
              {...axisProps}
            />
            <ReferenceLine y={0} stroke="var(--chart-context)" />
            <Tooltip
              cursor={{ stroke: 'var(--chart-context)', strokeWidth: 1 }}
              content={({ active, label, payload }) => (
                <TooltipBox
                  active={active}
                  label={label as string}
                  rows={(payload ?? []).flatMap((item) => {
                    const value = num(item.value)
                    if (value === null) return []
                    const isPortfolio = item.dataKey === 'portfolio'
                    return [
                      {
                        name: isPortfolio ? 'Portfolio' : (benchmarkLabel ?? 'Benchmark'),
                        color: isPortfolio ? PORTFOLIO : BENCHMARK,
                        value: formatPercent(value),
                      },
                    ]
                  })}
                />
              )}
            />
            <Line
              dataKey="portfolio"
              stroke={PORTFOLIO}
              strokeWidth={2}
              dot={false}
              activeDot={{ r: 4, stroke: 'var(--color-surface)', strokeWidth: 2, fill: PORTFOLIO }}
              isAnimationActive={false}
              connectNulls
            />
            {hasBenchmark && (
              <Line
                dataKey="benchmark"
                stroke={BENCHMARK}
                strokeWidth={2}
                strokeDasharray="6 3"
                dot={false}
                activeDot={{
                  r: 4,
                  stroke: 'var(--color-surface)',
                  strokeWidth: 2,
                  fill: BENCHMARK,
                }}
                isAnimationActive={false}
                connectNulls
              />
            )}
          </LineChart>
        </ResponsiveContainer>
      </div>
      <figcaption className="mt-2 text-xs text-slate-500">
        Growth of ₹1 invested at the start of the window, with deposits and withdrawals removed
        {hasBenchmark ? `, against the ${benchmarkLabel} price index` : ''}.
      </figcaption>
    </figure>
  )
}

/** What the portfolio is worth vs the money put in. The gap between them is the gain. */
export function ValueChart({ series }: { series: SeriesPoint[] }) {
  const data: Row[] = series.map((p) => ({
    date: p.date,
    value: p.total_value !== null ? Number(p.total_value) : null,
    contributions: Number(p.net_contributions),
  }))
  return (
    <figure aria-label="Value and contributions chart">
      <Legend
        items={[
          { name: 'Portfolio value', color: PORTFOLIO },
          { name: 'Net money put in', color: CONTRIBUTIONS, dashed: true },
        ]}
      />
      <div className="h-56">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} syncId={SYNC_ID} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke={GRID} />
            <XAxis dataKey="date" tickFormatter={dateTick(series)} minTickGap={48} {...axisProps} />
            <YAxis
              tickFormatter={moneyTick(data.flatMap((d) => [num(d.value), num(d.contributions)]))}
              width={80}
              axisLine={false}
              domain={['auto', 'auto']}
              {...axisProps}
            />
            <Tooltip
              cursor={{ stroke: 'var(--chart-context)', strokeWidth: 1 }}
              content={({ active, label, payload }) => (
                <TooltipBox
                  active={active}
                  label={label as string}
                  rows={(payload ?? []).flatMap((item) => {
                    const value = num(item.value)
                    if (value === null) return []
                    const isValue = item.dataKey === 'value'
                    return [
                      {
                        name: isValue ? 'Value' : 'Money put in',
                        color: isValue ? PORTFOLIO : CONTRIBUTIONS,
                        value: formatINR(value),
                      },
                    ]
                  })}
                />
              )}
            />
            <Line
              type="stepAfter"
              dataKey="contributions"
              stroke={CONTRIBUTIONS}
              strokeWidth={2}
              strokeDasharray="6 3"
              dot={false}
              isAnimationActive={false}
            />
            <Line
              dataKey="value"
              stroke={PORTFOLIO}
              strokeWidth={2}
              dot={false}
              activeDot={{ r: 4, stroke: 'var(--color-surface)', strokeWidth: 2, fill: PORTFOLIO }}
              isAnimationActive={false}
              connectNulls={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <figcaption className="mt-2 text-xs text-slate-500">
        Total value (cash + holdings at the stored close). Gaps mean a day could not be valued.
      </figcaption>
    </figure>
  )
}

export function DrawdownChart({ series }: { series: SeriesPoint[] }) {
  const data: Row[] = series.map((p) => ({ date: p.date, drawdown: p.drawdown }))
  return (
    <figure aria-label="Drawdown chart">
      <div className="h-40">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={data} syncId={SYNC_ID} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke={GRID} />
            <XAxis dataKey="date" tickFormatter={dateTick(series)} minTickGap={48} {...axisProps} />
            <YAxis
              tickFormatter={percentTick(data.map((d) => num(d.drawdown)))}
              width={52}
              axisLine={false}
              domain={['auto', 0]}
              {...axisProps}
            />
            <Tooltip
              cursor={{ stroke: 'var(--chart-context)', strokeWidth: 1 }}
              content={({ active, label, payload }) => {
                const value = num(payload?.[0]?.value)
                return (
                  <TooltipBox
                    active={active}
                    label={label as string}
                    rows={
                      value === null
                        ? []
                        : [{ name: 'Below the high', color: DRAWDOWN, value: formatPercent(value) }]
                    }
                  />
                )
              }}
            />
            <Area
              type="linear"
              dataKey="drawdown"
              stroke={DRAWDOWN}
              strokeWidth={2}
              fill={DRAWDOWN}
              fillOpacity={0.15}
              isAnimationActive={false}
            />
          </AreaChart>
        </ResponsiveContainer>
      </div>
      <figcaption className="mt-2 text-xs text-slate-500">
        How far the time-weighted value was below its previous high on each day.
      </figcaption>
    </figure>
  )
}

/** One rolling statistic per chart: never two scales on one axis. */
export function RollingChart({
  series,
  field,
  label,
  format,
  window,
}: {
  series: SeriesPoint[]
  field: 'rolling_volatility' | 'rolling_sharpe'
  label: string
  format: (v: number) => string
  window: number
}) {
  const data: Row[] = series.map((p) => ({ date: p.date, value: p[field] }))
  const available = data.some((d) => d.value !== null)
  return (
    <figure aria-label={`${label} chart`}>
      <figcaption className="mb-1 text-sm font-medium text-slate-700">
        {label} <span className="font-normal text-slate-500">({window}-day window)</span>
      </figcaption>
      {available ? (
        <div className="h-40">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart
              data={data}
              syncId={SYNC_ID}
              margin={{ top: 8, right: 8, bottom: 0, left: 0 }}
            >
              <CartesianGrid vertical={false} stroke={GRID} />
              <XAxis
                dataKey="date"
                tickFormatter={dateTick(series)}
                minTickGap={48}
                {...axisProps}
              />
              <YAxis
                tickFormatter={
                  field === 'rolling_volatility'
                    ? percentTick(data.map((d) => num(d.value)))
                    : (v: number) => v.toFixed(1)
                }
                width={48}
                axisLine={false}
                {...axisProps}
              />
              {field === 'rolling_sharpe' && <ReferenceLine y={0} stroke="var(--chart-context)" />}
              <Tooltip
                cursor={{ stroke: 'var(--chart-context)', strokeWidth: 1 }}
                content={({ active, label: day, payload }) => {
                  const value = num(payload?.[0]?.value)
                  return (
                    <TooltipBox
                      active={active}
                      label={day as string}
                      rows={
                        value === null
                          ? []
                          : [{ name: label, color: PORTFOLIO, value: format(value) }]
                      }
                    />
                  )
                }}
              />
              <Line
                dataKey="value"
                stroke={PORTFOLIO}
                strokeWidth={2}
                dot={false}
                isAnimationActive={false}
                connectNulls={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      ) : (
        <p className="rounded-lg bg-slate-50 p-4 text-xs text-slate-500">
          Needs at least {window} daily returns in the window.
        </p>
      )}
    </figure>
  )
}
