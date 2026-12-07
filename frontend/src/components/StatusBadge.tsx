type Tone = 'ok' | 'down' | 'pending'

const TONES: Record<Tone, { dot: string; text: string; ring: string }> = {
  ok: { dot: 'bg-emerald-500', text: 'text-emerald-700', ring: 'ring-emerald-200 bg-emerald-50' },
  down: { dot: 'bg-rose-500', text: 'text-rose-700', ring: 'ring-rose-200 bg-rose-50' },
  pending: { dot: 'bg-slate-400', text: 'text-slate-600', ring: 'ring-slate-200 bg-slate-50' },
}

export function StatusBadge({ tone, label }: { tone: Tone; label: string }) {
  const style = TONES[tone]
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ${style.ring} ${style.text}`}
    >
      <span aria-hidden className={`h-1.5 w-1.5 rounded-full ${style.dot}`} />
      {label}
    </span>
  )
}
