import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import type { OptimizationBacktest, OptimizationReport } from '../types/api'
import { formatDate, formatPercent } from '../utils/format'

// Four methods, validated for all pairs (colour-blind separation included). Today's weights and
// the benchmark are references, so they wear neutral inks; the tables repeat every number.
const COLORS: Record<string, string> = {
  EQUAL_WEIGHT: 'var(--chart-blue)',
  MIN_VARIANCE: 'var(--chart-aqua)',
  RISK_PARITY: 'var(--chart-violet)',
  MAX_SHARPE: 'var(--chart-orange)',
  CURRENT: 'var(--chart-ink)',
  BENCHMARK: 'var(--chart-muted)',
}
const STOCK = 'var(--chart-stock)'
const FRONTIER = 'var(--chart-axis)'
const GRID = 'var(--chart-grid)'
const AXIS = { tick: { fill: 'var(--chart-axis)', fontSize: 11 }, tickLine: false } as const

const pct = (v: number) => `${(v * 100).toFixed(0)}%`
const color = (method: string) => COLORS[method] ?? FRONTIER

interface Dot {
  x: number
  y: number
  name: string
}

/** Risk against expected return: the stocks, the best possible combinations, and the methods. */
export function FrontierChart({ report }: { report: OptimizationReport }) {
  const portfolios = [report.current, ...report.portfolios].filter((p) => p.available)
  const curve: Dot[] = report.frontier.map((p) => ({
    x: p.volatility,
    y: p.expected_return,
    name: 'Efficient frontier',
  }))
  const stocks: Dot[] = report.assets.map((a) => ({
    x: a.volatility,
    y: a.expected_return,
    name: a.symbol,
  }))
  return (
    <figure aria-label="Efficient frontier chart">
      <ul className="mb-2 flex flex-wrap gap-4 text-xs text-slate-600" aria-label="Legend">
        {portfolios.map((p) => (
          <li key={p.method} className="flex items-center gap-1.5">
            <span
              aria-hidden
              className="h-2.5 w-2.5 rounded-full"
              style={{ background: color(p.method) }}
            />
            {p.label}
          </li>
        ))}
        <li className="flex items-center gap-1.5">
          <span aria-hidden className="h-0.5 w-4" style={{ background: FRONTIER }} />
          Efficient frontier
        </li>
        <li className="flex items-center gap-1.5">
          <span aria-hidden className="h-2 w-2 rounded-full" style={{ background: STOCK }} />
          Single stocks
        </li>
      </ul>
      <div className="h-80">
        <ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ top: 8, right: 16, bottom: 16, left: 8 }}>
            <CartesianGrid stroke={GRID} />
            <XAxis
              type="number"
              dataKey="x"
              domain={['auto', 'auto']}
              tickFormatter={pct}
              label={{
                value: 'Estimated volatility',
                position: 'insideBottom',
                offset: -8,
                fontSize: 11,
                fill: 'var(--chart-axis)',
              }}
              {...AXIS}
            />
            <YAxis
              type="number"
              dataKey="y"
              domain={['auto', 'auto']}
              tickFormatter={(v: number) => `${(v * 100).toFixed(1)}%`}
              width={64}
              label={{
                value: 'Expected return',
                angle: -90,
                position: 'insideLeft',
                fontSize: 11,
                fill: 'var(--chart-axis)',
                dy: 45,
              }}
              {...AXIS}
            />
            <Tooltip
              cursor={false}
              content={({ active, payload }) => {
                const dot = payload?.[0]?.payload as Dot | undefined
                if (!active || !dot) return null
                return (
                  <div className="rounded-lg border border-slate-200 bg-surface px-3 py-2 text-xs shadow-md">
                    <p className="font-medium text-slate-900">{dot.name}</p>
                    <p className="figure text-slate-600">
                      volatility {(dot.x * 100).toFixed(1)}%, expected {(dot.y * 100).toFixed(1)}%
                    </p>
                  </div>
                )
              }}
            />
            <Scatter data={stocks} fill={STOCK} isAnimationActive={false} />
            <Scatter
              data={curve}
              line={{ stroke: FRONTIER, strokeWidth: 2 }}
              shape={() => <g />}
              isAnimationActive={false}
            />
            {portfolios.map((p) => (
              <Scatter
                key={p.method}
                data={[{ x: p.volatility ?? 0, y: p.expected_return ?? 0, name: p.label }]}
                isAnimationActive={false}
                shape={({ cx, cy }: { cx?: number; cy?: number }) => (
                  <circle
                    cx={cx}
                    cy={cy}
                    r={6}
                    fill={color(p.method)}
                    stroke="var(--color-surface)"
                    strokeWidth={2}
                  />
                )}
              />
            ))}
          </ScatterChart>
        </ResponsiveContainer>
      </div>
    </figure>
  )
}

/** What ₹1 became under each method during the walk-forward test. */
export function BacktestChart({ backtest }: { backtest: OptimizationBacktest }) {
  const data = backtest.curve_dates.map((day, i) => {
    const row: Record<string, number | string> = { date: day }
    for (const [name, curve] of Object.entries(backtest.curves)) row[name] = (curve[i] ?? 1) - 1
    return row
  })
  const label = (method: string) =>
    backtest.strategies.find((s) => s.method === method)?.label ?? method
  const methods = backtest.strategies.map((s) => s.method)
  return (
    <figure aria-label="Walk-forward growth chart">
      <ul className="mb-2 flex flex-wrap gap-4 text-xs text-slate-600" aria-label="Legend">
        {methods.map((m) => (
          <li key={m} className="flex items-center gap-1.5">
            <svg width="16" height="4" aria-hidden>
              <line
                x1="0"
                y1="2"
                x2="16"
                y2="2"
                stroke={color(m)}
                strokeWidth="2"
                strokeDasharray={m === 'BENCHMARK' ? '4 2' : undefined}
              />
            </svg>
            {label(m)}
          </li>
        ))}
      </ul>
      <div className="h-72">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke={GRID} />
            <XAxis
              dataKey="date"
              minTickGap={48}
              tickFormatter={(iso: string) =>
                new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-IN', {
                  month: 'short',
                  year: '2-digit',
                  timeZone: 'UTC',
                })
              }
              {...AXIS}
            />
            <YAxis tickFormatter={pct} width={52} axisLine={false} {...AXIS} />
            <ReferenceLine y={0} stroke="var(--chart-context)" />
            <Tooltip
              cursor={{ stroke: 'var(--chart-context)', strokeWidth: 1 }}
              content={({ active, label: day, payload }) =>
                active && day ? (
                  <div className="rounded-lg border border-slate-200 bg-surface px-3 py-2 text-xs shadow-md">
                    <p className="mb-1 font-medium text-slate-900">{formatDate(String(day))}</p>
                    <dl className="figure grid grid-cols-[auto_auto] gap-x-4 gap-y-0.5 text-slate-600">
                      {(payload ?? []).map((item) => (
                        <div key={String(item.dataKey)} className="contents">
                          <dt className="flex items-center gap-1.5">
                            <span
                              aria-hidden
                              className="h-0.5 w-3"
                              style={{ background: color(String(item.dataKey)) }}
                            />
                            {label(String(item.dataKey))}
                          </dt>
                          <dd className="text-right font-medium text-slate-900">
                            {typeof item.value === 'number' ? formatPercent(item.value, 1) : '—'}
                          </dd>
                        </div>
                      ))}
                    </dl>
                  </div>
                ) : null
              }
            />
            {methods.map((m) => (
              <Line
                key={m}
                dataKey={m}
                stroke={color(m)}
                strokeWidth={2}
                strokeDasharray={m === 'BENCHMARK' ? '6 3' : undefined}
                dot={false}
                isAnimationActive={false}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </figure>
  )
}
