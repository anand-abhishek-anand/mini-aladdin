import { useId, useState, type ReactNode } from 'react'

/** Plain-language definitions shown on hover/focus next to financial jargon. */
export const GLOSSARY = {
  ohlcv:
    'Open, High, Low, Close, Volume: the first, highest, lowest and last traded price of the day, and the number of shares traded.',
  adjClose:
    'Close adjusted for splits and dividends, so the series is comparable over time. Use it for returns; use the raw close to see what actually traded.',
  freshness:
    'How recent the latest stored end-of-day bar is compared with the latest trading day whose bar should already be published.',
  eod: 'End-of-day data: one bar per trading day, published after the market closes. This is not real-time data.',
  synthetic:
    'Simulated prices from a mathematical model (geometric Brownian motion). Useful offline; never real market data.',
} as const

export function Term({ children, definition }: { children: ReactNode; definition: string }) {
  const [open, setOpen] = useState(false)
  const id = useId()
  return (
    <span className="relative inline-flex items-center gap-1">
      {children}
      <button
        type="button"
        aria-label="What does this mean?"
        aria-describedby={open ? id : undefined}
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        className="inline-flex h-4 w-4 items-center justify-center rounded-full border border-slate-300 text-[10px] leading-none text-slate-500 hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:outline-none"
      >
        ?
      </button>
      {open && (
        <span
          id={id}
          role="tooltip"
          className="absolute top-6 left-0 z-20 w-72 max-w-[70vw] rounded-lg bg-slate-900 p-3 text-xs font-normal leading-relaxed text-on-ink normal-case shadow-lg"
        >
          {definition}
        </span>
      )}
    </span>
  )
}
