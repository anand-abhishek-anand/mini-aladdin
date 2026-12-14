import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import type { HistogramBin } from '../types/api'
import { formatINR } from '../utils/format'

// Validated palette: slot 1 blue for ordinary outcomes, the loss red (as used for drawdowns)
// for outcomes beyond VaR. Marker lines use the text ink so they never compete with the bars.
const OUTCOME = 'var(--chart-blue)'
const TAIL = 'var(--chart-red)'
const MARKER = 'var(--chart-ink)'
const GRID = 'var(--chart-grid)'
const AXIS_INK = 'var(--chart-axis)'

interface Bin {
  mid: number
  start: number
  end: number
  count: number
  share: number
  tail: boolean
}

function pct(v: number, digits = 1): string {
  return `${(v * 100).toFixed(digits)}%`
}

/** Round return ticks (multiples of 0.5%, 1%, 2%, 5%...) spanning [low, high], about six. */
export function returnTicks(low: number, high: number): number[] {
  const steps = [0.0025, 0.005, 0.01, 0.02, 0.025, 0.05, 0.1, 0.2, 0.5]
  const step = steps.find((s) => (high - low) / s <= 7) ?? 1
  const ticks: number[] = []
  for (let t = Math.ceil(low / step) * step; t <= high + 1e-12; t += step) {
    ticks.push(Math.round(t / step) * step + 0) // + 0 turns -0 into 0
  }
  return ticks
}

/**
 * Histogram of portfolio returns over the horizon (historical windows or simulations), with
 * VaR and CVaR marked as *returns* (−VaR, −CVaR) on the same axis. Bins entirely beyond −VaR
 * are the tail that CVaR averages.
 */
export function LossDistributionChart({
  bins,
  varLoss,
  cvarLoss,
  confidence,
  totalValue,
  horizonDays,
}: {
  bins: HistogramBin[]
  varLoss: number
  cvarLoss: number
  confidence: number
  totalValue: number
  horizonDays: number
}) {
  const total = bins.reduce((sum, b) => sum + b.count, 0) || 1
  const data: Bin[] = bins.map((b) => ({
    mid: (b.start + b.end) / 2,
    start: b.start,
    end: b.end,
    count: b.count,
    share: b.count / total,
    tail: b.end <= -varLoss + 1e-12,
  }))
  // The axis spans the bins' outer edges so the first and last bars are not clipped.
  const low = bins[0]?.start ?? -0.01
  const high = bins[bins.length - 1]?.end ?? 0.01
  const ticks = returnTicks(low, high)
  const tickStep = ticks.length > 1 ? (ticks[1] ?? 0) - (ticks[0] ?? 0) : 0.01
  const tickDigits = tickStep >= 0.01 - 1e-12 ? 0 : 1
  const level = pct(confidence, confidence * 100 === Math.round(confidence * 100) ? 0 : 1)
  const days = horizonDays === 1 ? '1-day' : `${horizonDays}-day`
  return (
    <figure aria-label={`Distribution of ${days} portfolio returns`}>
      <ul className="mb-2 flex flex-wrap gap-4 text-xs text-slate-600" aria-label="Legend">
        <li className="flex items-center gap-1.5">
          <span aria-hidden className="h-2.5 w-2.5 rounded-sm" style={{ background: OUTCOME }} />
          Outcomes
        </li>
        <li className="flex items-center gap-1.5">
          <span aria-hidden className="h-2.5 w-2.5 rounded-sm" style={{ background: TAIL }} />
          Beyond VaR (the tail)
        </li>
        <li className="flex items-center gap-1.5">
          <svg width="16" height="4" aria-hidden>
            <line x1="0" y1="2" x2="16" y2="2" stroke={MARKER} strokeWidth="2" />
          </svg>
          VaR {level}
        </li>
        <li className="flex items-center gap-1.5">
          <svg width="16" height="4" aria-hidden>
            <line
              x1="0"
              y1="2"
              x2="16"
              y2="2"
              stroke={MARKER}
              strokeWidth="2"
              strokeDasharray="4 2"
            />
          </svg>
          CVaR {level}
        </li>
      </ul>
      <div className="h-64">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart
            data={data}
            margin={{ top: 20, right: 12, bottom: 0, left: 0 }}
            barCategoryGap={1}
          >
            <CartesianGrid vertical={false} stroke={GRID} />
            <XAxis
              dataKey="mid"
              type="number"
              domain={[low, high]}
              ticks={ticks}
              tickFormatter={(v: number) => pct(v, tickDigits)}
              tick={{ fill: AXIS_INK, fontSize: 11 }}
              tickLine={false}
            />
            <YAxis
              tickFormatter={(v: number) => pct(v, 0)}
              dataKey="share"
              width={40}
              axisLine={false}
              tick={{ fill: AXIS_INK, fontSize: 11 }}
              tickLine={false}
            />
            <Tooltip
              cursor={{ fill: 'rgba(148, 163, 184, 0.15)' }}
              content={({ active, payload }) => {
                const bin = payload?.[0]?.payload as Bin | undefined
                if (!active || !bin) return null
                return (
                  <div className="rounded-lg border border-slate-200 bg-surface px-3 py-2 text-xs shadow-md">
                    <p className="font-medium text-slate-900">
                      {pct(bin.start, 2)} to {pct(bin.end, 2)}
                    </p>
                    <p className="figure text-slate-600">
                      {formatINR(bin.start * totalValue)} to {formatINR(bin.end * totalValue)}
                    </p>
                    <p className="figure mt-1 text-slate-900">
                      {bin.count} outcome{bin.count === 1 ? '' : 's'} ({pct(bin.share)})
                    </p>
                  </div>
                )
              }}
            />
            <Bar dataKey="share" radius={[4, 4, 0, 0]} isAnimationActive={false}>
              {data.map((bin) => (
                <Cell key={bin.mid} fill={bin.tail ? TAIL : OUTCOME} />
              ))}
            </Bar>
            <ReferenceLine
              x={-varLoss}
              stroke={MARKER}
              strokeWidth={2}
              label={{
                value: 'VaR',
                dx: 12, // CVaR is always further left: move the labels apart
                position: 'top',
                fill: MARKER,
                fontSize: 11,
              }}
            />
            <ReferenceLine
              x={-cvarLoss}
              stroke={MARKER}
              strokeWidth={2}
              strokeDasharray="4 2"
              label={{
                value: 'CVaR',
                dx: -16,
                position: 'top',
                fill: MARKER,
                fontSize: 11,
              }}
            />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <figcaption className="mt-2 text-xs text-slate-500">
        Share of {days} outcomes by portfolio return. VaR ({pct(-varLoss, 2)}) is the cut-off for
        the worst {pct(1 - confidence, 0)}; CVaR ({pct(-cvarLoss, 2)}) is their average. The
        far-left bars show losses beyond VaR do happen.
      </figcaption>
    </figure>
  )
}
