import type { ReactNode } from 'react'

export function Tile({
  label,
  children,
  sub,
}: {
  label: string
  children: ReactNode
  sub?: string
}) {
  return (
    <div className="rounded-xl border border-slate-200 bg-surface p-3 shadow-sm sm:p-4">
      <p className="text-xs text-slate-500">{label}</p>
      <p className="figure mt-1 font-semibold break-words text-slate-900 sm:text-lg">{children}</p>
      {sub && <p className="text-xs text-slate-500">{sub}</p>}
    </div>
  )
}
