import { formatINR, formatPercent } from '../utils/format'

/** Gains and losses carry a sign and an arrow, not just a colour. */
export function Pnl({ value, pct }: { value: string | null; pct?: string | null }) {
  if (value === null) return <span className="text-slate-400">—</span>
  const n = Number(value)
  const tone = n > 0 ? 'text-emerald-700' : n < 0 ? 'text-rose-700' : 'text-slate-700'
  const arrow = n > 0 ? '▲' : n < 0 ? '▼' : ''
  return (
    <span className={`figure ${tone}`}>
      <span aria-hidden>{arrow} </span>
      {n > 0 ? '+' : n < 0 ? '−' : ''}
      {formatINR(Math.abs(n))}
      {pct != null && <span className="text-xs"> ({formatPercent(Number(pct))})</span>}
    </span>
  )
}
