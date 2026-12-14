import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import type { MLCandidateScore, MLFold } from '../types/api'
import { formatDate } from '../utils/format'

// Learned models take categorical slots 1 and 2 (blue, orange). Baselines are reference lines,
// not competitors to tell apart by hue: neutral inks, dashed, so "model vs baseline" reads at
// a glance and the legend names each one.
const MODEL_COLORS = ['var(--chart-blue)', 'var(--chart-orange)']
const BASELINE_INKS = ['var(--chart-axis)', 'var(--chart-muted)']
const GRID = 'var(--chart-grid)'
const AXIS_INK = 'var(--chart-axis)'

interface Row {
  fold: string
  window: string
  [candidate: string]: number | string | null
}

/**
 * One line per candidate: its out-of-sample score in each walk-forward fold (lower is better).
 * A model that is below the dashed baselines in most folds is consistently useful; one that
 * wins on average because of a single fold is not.
 */
export function FoldScoresChart({
  candidates,
  folds,
  metricLabel,
}: {
  candidates: MLCandidateScore[]
  folds: MLFold[]
  metricLabel: string
}) {
  const rows: Row[] = folds.map((fold, i) => {
    const row: Row = {
      fold: `Fold ${fold.fold}`,
      window: `${formatDate(fold.test_start)} – ${formatDate(fold.test_end)}`,
    }
    for (const c of candidates) row[c.name] = c.fold_scores[i] ?? null
    return row
  })
  const baselines = candidates.filter((c) => c.baseline).map((c) => c.name)
  const learned = candidates.filter((c) => !c.baseline).map((c) => c.name)
  const style = (c: MLCandidateScore): { stroke: string; dash?: string } => {
    if (c.baseline) {
      const i = baselines.indexOf(c.name) % 2
      return { stroke: BASELINE_INKS[i] ?? AXIS_INK, dash: i === 0 ? '6 4' : '2 3' }
    }
    return { stroke: MODEL_COLORS[learned.indexOf(c.name) % 2] ?? AXIS_INK }
  }
  return (
    <figure>
      <figcaption className="sr-only">
        {metricLabel} per walk-forward fold for each candidate; lower is better.
      </figcaption>
      <ResponsiveContainer width="100%" height={260}>
        <LineChart data={rows} margin={{ top: 8, right: 16, bottom: 4, left: 8 }}>
          <CartesianGrid stroke={GRID} vertical={false} />
          <XAxis dataKey="fold" tick={{ fill: AXIS_INK, fontSize: 12 }} tickLine={false} />
          <YAxis
            tick={{ fill: AXIS_INK, fontSize: 12 }}
            tickLine={false}
            axisLine={false}
            width={56}
            domain={['auto', 'auto']}
            tickFormatter={(v: number) => v.toFixed(3)}
            label={{
              value: metricLabel,
              angle: -90,
              position: 'insideLeft',
              fill: AXIS_INK,
              fontSize: 11,
              dy: 70,
            }}
          />
          <Tooltip
            formatter={(value, name) => [
              typeof value === 'number' ? value.toFixed(4) : '—',
              candidates.find((c) => c.name === name)?.label ?? String(name),
            ]}
            labelFormatter={(label, payload) =>
              `${String(label)}: ${String(payload[0]?.payload?.window ?? '')}`
            }
          />
          <Legend
            formatter={(name: string) => candidates.find((c) => c.name === name)?.label ?? name}
            wrapperStyle={{ fontSize: 12, color: 'var(--chart-ink)' }}
          />
          {candidates.map((c) => (
            <Line
              key={c.name}
              type="linear"
              dataKey={c.name}
              stroke={style(c).stroke}
              strokeDasharray={style(c).dash}
              strokeWidth={2}
              dot={{ r: 4, strokeWidth: 2, fill: 'var(--color-surface)' }}
              activeDot={{ r: 5 }}
              isAnimationActive={false}
              connectNulls
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </figure>
  )
}
