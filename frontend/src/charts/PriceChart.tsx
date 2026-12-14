import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import type { PriceBar } from '../types/api'
import { formatDate, formatIndianCompact, formatINR, formatNumber } from '../utils/format'

/** Validated single-series colour (passes lightness, chroma and 3:1 contrast on white). */
const SERIES = 'var(--chart-blue)'
const VOLUME = 'var(--chart-blue-soft)' // same hue, lighter step: volume is secondary context
const GRID = 'var(--chart-grid)'
const AXIS_INK = 'var(--chart-axis)'
const SYNC_ID = 'price-volume' // shared crosshair between the two charts

export type PriceBasis = 'close' | 'adj_close'

interface Point extends PriceBar {
  value: number | null
}

const shortTick = (iso: string) => {
  const d = new Date(`${iso}T00:00:00Z`)
  return d.toLocaleDateString('en-IN', { month: 'short', year: '2-digit', timeZone: 'UTC' })
}

function PriceTooltip({
  active,
  payload,
  basis,
}: {
  active?: boolean
  payload?: { payload: Point }[]
  basis: PriceBasis
}) {
  const point = payload?.[0]?.payload
  if (!active || !point) return null
  return (
    <div className="rounded-lg border border-slate-200 bg-surface px-3 py-2 text-xs shadow-md">
      <p className="mb-1 font-medium text-slate-900">{formatDate(point.trade_date)}</p>
      <dl className="figure grid grid-cols-[auto_auto] gap-x-4 gap-y-0.5 text-slate-600">
        <dt>{basis === 'close' ? 'Close' : 'Adj. close'}</dt>
        <dd className="text-right font-medium text-slate-900">
          {point.value !== null ? formatINR(point.value) : '—'}
        </dd>
        <dt>Open</dt>
        <dd className="text-right">{formatINR(point.open)}</dd>
        <dt>High</dt>
        <dd className="text-right">{formatINR(point.high)}</dd>
        <dt>Low</dt>
        <dd className="text-right">{formatINR(point.low)}</dd>
        {point.volume !== null && (
          <>
            <dt>Volume</dt>
            <dd className="text-right">{formatNumber(point.volume)}</dd>
          </>
        )}
      </dl>
    </div>
  )
}

export function PriceChart({ bars, basis }: { bars: PriceBar[]; basis: PriceBasis }) {
  const data: Point[] = bars.map((bar) => ({
    ...bar,
    value: basis === 'close' ? bar.close : bar.adj_close,
  }))
  const hasVolume = bars.some((bar) => bar.volume !== null && bar.volume > 0)

  return (
    <figure aria-label="Price history chart">
      <div className="h-72">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} syncId={SYNC_ID} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke={GRID} />
            <XAxis
              dataKey="trade_date"
              tickFormatter={shortTick}
              minTickGap={48}
              tick={{ fill: AXIS_INK, fontSize: 11 }}
              tickLine={false}
              axisLine={{ stroke: GRID }}
            />
            <YAxis
              domain={['auto', 'auto']}
              tickFormatter={(v: number) => `₹${formatIndianCompact(v)}`}
              tick={{ fill: AXIS_INK, fontSize: 11 }}
              tickLine={false}
              axisLine={false}
              width={72}
            />
            <Tooltip
              content={<PriceTooltip basis={basis} />}
              cursor={{ stroke: 'var(--chart-context)', strokeWidth: 1 }}
            />
            <Line
              type="linear"
              dataKey="value"
              stroke={SERIES}
              strokeWidth={2}
              dot={false}
              activeDot={{ r: 4, stroke: 'var(--color-surface)', strokeWidth: 2, fill: SERIES }}
              isAnimationActive={false}
              connectNulls={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
      {hasVolume && (
        <div className="mt-1 h-20" aria-label="Volume chart">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart
              data={data}
              syncId={SYNC_ID}
              margin={{ top: 4, right: 8, bottom: 0, left: 0 }}
            >
              <XAxis dataKey="trade_date" hide />
              <YAxis
                tickFormatter={(v: number) => formatIndianCompact(v)}
                tick={{ fill: AXIS_INK, fontSize: 10 }}
                tickLine={false}
                axisLine={false}
                width={72}
                tickCount={3}
              />
              <Tooltip content={() => null} cursor={{ fill: 'var(--chart-hover)' }} />
              <Bar dataKey="volume" fill={VOLUME} radius={[2, 2, 0, 0]} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
      <figcaption className="mt-2 text-xs text-slate-500">
        Daily {basis === 'close' ? 'closing price' : 'adjusted closing price'} in INR
        {hasVolume ? '; shares traded per day below' : ''}. Hover for open, high, low and volume.
      </figcaption>
    </figure>
  )
}
