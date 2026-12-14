import type { ReactNode } from 'react'

interface CardProps {
  title: string
  aside?: ReactNode
  children: ReactNode
}

export function Card({ title, aside, children }: CardProps) {
  return (
    <section
      aria-label={title}
      className="min-w-0 rounded-xl border border-slate-200 bg-surface p-5 shadow-sm"
    >
      <header className="mb-4 flex items-center justify-between gap-3">
        <h2 className="text-sm font-semibold tracking-wide text-slate-700 uppercase">{title}</h2>
        {aside}
      </header>
      {children}
    </section>
  )
}

export function Field({ label, value }: { label: ReactNode; value: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-t border-slate-100 py-2 first:border-t-0">
      <dt className="text-sm text-slate-500">{label}</dt>
      <dd className="figure text-right font-mono text-sm text-slate-900">{value}</dd>
    </div>
  )
}
