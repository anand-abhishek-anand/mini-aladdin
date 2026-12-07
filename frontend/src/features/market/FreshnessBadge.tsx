import type { Freshness, FreshnessStatus } from '../../types/api'

/** Status is shown by icon + words, never by colour alone. */
const STYLES: Record<FreshnessStatus, { icon: string; label: string; className: string }> = {
  FRESH: { icon: '●', label: 'Up to date', className: 'bg-emerald-50 text-emerald-800 ring-emerald-200' },
  DELAYED: { icon: '◐', label: 'Delayed', className: 'bg-amber-50 text-amber-900 ring-amber-200' },
  STALE: { icon: '▲', label: 'Stale', className: 'bg-rose-50 text-rose-800 ring-rose-200' },
  NO_DATA: { icon: '○', label: 'No data', className: 'bg-slate-50 text-slate-700 ring-slate-200' },
}

export function FreshnessBadge({ freshness }: { freshness: Freshness }) {
  const style = STYLES[freshness.status]
  return (
    <span
      title={freshness.message}
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ${style.className}`}
    >
      <span aria-hidden>{style.icon}</span>
      {style.label}
    </span>
  )
}
