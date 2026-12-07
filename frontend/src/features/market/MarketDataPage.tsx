import { useParams } from 'react-router'

import { InstrumentPanel } from './InstrumentPanel'
import { InstrumentSearch } from './InstrumentSearch'

export function MarketDataPage() {
  const { symbol } = useParams() // React Router decodes %5ENSEI back to ^NSEI

  return (
    <div className="grid gap-6 lg:grid-cols-[16rem_minmax(0,1fr)]">
      <InstrumentSearch />
      <div className="min-w-0">
        {symbol ? (
          <InstrumentPanel key={symbol} symbol={symbol} />
        ) : (
          <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
            <h1 className="text-xl font-semibold text-slate-900">Market data</h1>
            <p className="mx-auto mt-2 max-w-md text-sm text-slate-500">
              Pick an instrument to see its daily price history, how fresh the data is, and the
              quality checks run on it. Prices are end-of-day, not real-time.
            </p>
          </div>
        )}
      </div>
    </div>
  )
}
