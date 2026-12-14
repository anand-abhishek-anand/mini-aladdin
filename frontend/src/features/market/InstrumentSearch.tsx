import { useState } from 'react'
import { NavLink } from 'react-router'

import { formatDate } from '../../utils/format'
import { useInstrumentSearch } from './useMarketData'

export function InstrumentSearch() {
  const [query, setQuery] = useState('')
  const search = useInstrumentSearch(query)

  return (
    <section aria-label="Instrument search" className="flex min-h-0 flex-col">
      <label htmlFor="instrument-search" className="text-sm font-medium text-slate-700">
        Search NSE / BSE instruments
      </label>
      <input
        id="instrument-search"
        type="search"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="Symbol or company, e.g. RELIANCE, bank"
        autoComplete="off"
        className="mt-1.5 w-full rounded-lg border border-slate-300 bg-surface px-3 py-2 text-sm shadow-sm placeholder:text-slate-400 focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30 focus:outline-none"
      />

      <p className="mt-2 text-xs text-slate-500" aria-live="polite">
        {search.isPending
          ? 'Searching…'
          : search.data
            ? `${search.data.total} instrument${search.data.total === 1 ? '' : 's'}`
            : ''}
      </p>

      {search.isError && (
        <p role="alert" className="mt-2 rounded-lg bg-rose-50 p-3 text-sm text-rose-800">
          {search.error.message}
        </p>
      )}

      {search.data && search.data.items.length === 0 && (
        <p className="mt-4 rounded-lg border border-dashed border-slate-300 p-4 text-sm text-slate-500">
          No instruments match “{query}”. The universe covers large NSE/BSE companies and main
          indices.
        </p>
      )}

      <ul className="mt-2 max-h-[70vh] space-y-1 overflow-y-auto pr-1">
        {search.data?.items.map((item) => (
          <li key={item.id}>
            <NavLink
              to={`/market/${encodeURIComponent(item.symbol)}`}
              className={({ isActive }) =>
                `block rounded-lg px-3 py-2 transition ${
                  isActive ? 'bg-surface shadow-sm ring-1 ring-slate-300' : 'hover:bg-surface'
                }`
              }
            >
              <span className="flex items-baseline justify-between gap-2">
                <span className="font-mono text-sm font-semibold text-slate-900">
                  {item.symbol}
                </span>
                <span className="text-[11px] font-medium text-slate-500">{item.exchange}</span>
              </span>
              <span className="block truncate text-xs text-slate-600">{item.name}</span>
              <span className="block text-[11px] text-slate-400">
                {item.latest_trade_date
                  ? `Data to ${formatDate(item.latest_trade_date)}`
                  : 'No data synced yet'}
              </span>
            </NavLink>
          </li>
        ))}
      </ul>
    </section>
  )
}
