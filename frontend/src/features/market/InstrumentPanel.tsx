import { useState } from 'react'

import { PriceChart, type PriceBasis } from '../../charts/PriceChart'
import { Card } from '../../components/Card'
import { GLOSSARY, Term } from '../../components/Term'
import type { PriceBar, Provider } from '../../types/api'
import {
  formatDate,
  formatDateTimeIST,
  formatINR,
  formatNumber,
  formatPercent,
  isoDaysBefore,
} from '../../utils/format'
import { DataQualityPanel } from './DataQualityPanel'
import { FreshnessBadge } from './FreshnessBadge'
import { useDataStatus, usePriceHistory, useProviders, useSyncInstrument } from './useMarketData'

const RANGES = [
  { key: '1M', label: '1M', days: 31 },
  { key: '6M', label: '6M', days: 183 },
  { key: '1Y', label: '1Y', days: 366 },
  { key: '3Y', label: '3Y', days: 3 * 366 },
  { key: '5Y', label: '5Y', days: 5 * 366 },
  { key: 'ALL', label: 'All', days: null },
] as const
type RangeKey = (typeof RANGES)[number]['key']

const todayIso = () => new Date().toISOString().slice(0, 10)

function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string
  options: readonly { key: T; label: string }[]
  value: T
  onChange: (value: T) => void
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex rounded-lg bg-slate-100 p-0.5">
      {options.map((option) => (
        <button
          key={option.key}
          type="button"
          aria-pressed={value === option.key}
          onClick={() => onChange(option.key)}
          className={`rounded-md px-2.5 py-1 text-xs font-medium transition focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:outline-none ${
            value === option.key ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600 hover:text-slate-900'
          }`}
        >
          {option.label}
        </button>
      ))}
    </div>
  )
}

function SourceBanner({ provider }: { provider: Provider }) {
  if (provider.is_synthetic) {
    return (
      <div role="note" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
        <strong className="font-semibold">⚠ Synthetic demo data.</strong> {provider.disclaimer}{' '}
        <Term definition={GLOSSARY.synthetic}>
          <span className="sr-only">About synthetic data</span>
        </Term>
      </div>
    )
  }
  return (
    <p className="text-xs text-slate-500">
      Source: <span className="font-medium text-slate-700">{provider.label}</span>.{' '}
      {provider.disclaimer}{' '}
      <Term definition={GLOSSARY.eod}>
        <span className="sr-only">About end-of-day data</span>
      </Term>
    </p>
  )
}

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <p className="text-xs text-slate-500">{label}</p>
      <p className="figure mt-1 text-lg font-semibold text-slate-900">{value}</p>
      {sub && <p className="figure text-xs text-slate-500">{sub}</p>}
    </div>
  )
}

function PeriodStats({ bars, basis }: { bars: PriceBar[]; basis: PriceBasis }) {
  const first = bars[0]
  const last = bars[bars.length - 1]
  if (!first || !last) return null
  const pick = (bar: PriceBar) => (basis === 'close' ? bar.close : bar.adj_close)
  const startValue = pick(first)
  const endValue = pick(last)
  const change = startValue && endValue ? endValue / startValue - 1 : null
  const high = Math.max(...bars.map((b) => b.high))
  const low = Math.min(...bars.map((b) => b.low))
  return (
    <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
      <Stat label="Last close" value={formatINR(last.close)} sub={formatDate(last.trade_date)} />
      <Stat
        label={`Change (${basis === 'close' ? 'price' : 'adjusted'})`}
        value={change !== null ? formatPercent(change) : '—'}
        sub={`since ${formatDate(first.trade_date)}`}
      />
      <Stat label="Period high" value={formatINR(high)} />
      <Stat label="Period low" value={formatINR(low)} />
    </div>
  )
}

function RecentBarsTable({ bars }: { bars: PriceBar[] }) {
  const recent = bars.slice(-10).reverse()
  return (
    <table className="w-full text-left text-xs">
      <caption className="mb-2 text-left text-sm font-medium text-slate-700">
        <Term definition={GLOSSARY.ohlcv}>Latest 10 bars (OHLCV)</Term>
      </caption>
      <thead className="text-slate-500">
        <tr>
          {['Date', 'Open', 'High', 'Low', 'Close', 'Adj. close', 'Volume'].map((h) => (
            <th key={h} scope="col" className="py-1 pr-2 font-medium">
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody className="figure text-slate-700">
        {recent.map((bar) => (
          <tr key={bar.trade_date} className="border-t border-slate-100">
            <td className="py-1 pr-2">{formatDate(bar.trade_date)}</td>
            <td className="py-1 pr-2">{formatNumber(bar.open)}</td>
            <td className="py-1 pr-2">{formatNumber(bar.high)}</td>
            <td className="py-1 pr-2">{formatNumber(bar.low)}</td>
            <td className="py-1 pr-2 font-medium text-slate-900">{formatNumber(bar.close)}</td>
            <td className="py-1 pr-2">{bar.adj_close !== null ? formatNumber(bar.adj_close) : '—'}</td>
            <td className="py-1 pr-2">{bar.volume !== null ? formatNumber(bar.volume) : '—'}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function SyncControl({ symbol, provider }: { symbol: string; provider: Provider }) {
  const sync = useSyncInstrument(symbol)
  const result = sync.data
  return (
    <div className="flex flex-wrap items-center gap-3">
      <button
        type="button"
        onClick={() => sync.mutate(provider.name)}
        disabled={sync.isPending}
        className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white shadow-sm transition hover:bg-slate-700 focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:outline-none disabled:opacity-60"
      >
        {sync.isPending ? 'Syncing…' : `Sync from ${provider.label}`}
      </button>
      <span aria-live="polite" className="text-xs text-slate-600">
        {sync.isPending && 'Fetching, validating and storing bars. The first sync can take ~20 s.'}
        {sync.isSuccess && result && (
          <>
            <span className="text-emerald-700" aria-hidden>
              ✓{' '}
            </span>
            Synced: {result.rows_inserted} new, {result.rows_updated} updated,{' '}
            {result.rows_rejected} rejected
            {result.finished_at ? ` · ${formatDateTimeIST(result.finished_at)}` : ''}
          </>
        )}
      </span>
      {sync.isError && (
        <p role="alert" className="w-full rounded-lg bg-rose-50 p-3 text-sm text-rose-800">
          Sync failed ({sync.error.code}): {sync.error.message}
        </p>
      )}
    </div>
  )
}

export function InstrumentPanel({ symbol }: { symbol: string }) {
  const providers = useProviders()
  const [chosenSource, setChosenSource] = useState<string>()
  const [range, setRange] = useState<RangeKey>('1Y')
  const [basis, setBasis] = useState<PriceBasis>('close')

  const defaultProvider = providers.data?.find((p) => p.is_default)
  const source = chosenSource ?? defaultProvider?.name
  const provider = providers.data?.find((p) => p.name === source)
  const days = RANGES.find((r) => r.key === range)?.days ?? null
  const start = days ? isoDaysBefore(todayIso(), days) : undefined

  const prices = usePriceHistory(symbol, source, start)
  const status = useDataStatus(symbol, source)
  const history = prices.data

  if (providers.isError || prices.isError) {
    const error = providers.error ?? prices.error
    return (
      <p role="alert" className="rounded-lg bg-rose-50 p-4 text-sm text-rose-800">
        {error?.message}
      </p>
    )
  }
  if (!history || !provider) {
    return <p className="animate-pulse text-sm text-slate-500">Loading {symbol}…</p>
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">{history.name}</h1>
          <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-slate-500">
            <span className="font-mono font-medium text-slate-700">{history.symbol}</span>
            <FreshnessBadge freshness={history.freshness} />
            <Term definition={GLOSSARY.freshness}>
              <span className="text-xs">{history.freshness.message}</span>
            </Term>
          </p>
        </div>
        <label className="text-xs text-slate-600">
          Data source{' '}
          <select
            value={source}
            onChange={(event) => setChosenSource(event.target.value)}
            className="ml-1 rounded-md border border-slate-300 bg-white px-2 py-1 text-sm"
          >
            {providers.data?.map((p) => (
              <option key={p.name} value={p.name}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
      </header>

      <SourceBanner provider={provider} />

      {history.freshness.latest_trade_date === null ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center">
          <p className="text-sm text-slate-600">
            No {provider.label} prices are stored for {history.symbol} yet.
          </p>
          <div className="mt-4 flex justify-center">
            <SyncControl symbol={history.symbol} provider={provider} />
          </div>
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <Segmented label="Date range" options={RANGES} value={range} onChange={setRange} />
            <div className="flex items-center gap-2">
              <Segmented
                label="Price basis"
                options={[
                  { key: 'close', label: 'Close' },
                  { key: 'adj_close', label: 'Adjusted' },
                ]}
                value={basis}
                onChange={setBasis}
              />
              <Term definition={GLOSSARY.adjClose}>
                <span className="sr-only">Close versus adjusted close</span>
              </Term>
            </div>
          </div>

          {history.count === 0 ? (
            <p className="rounded-lg border border-dashed border-slate-300 p-6 text-center text-sm text-slate-500">
              No bars in this date range. Choose a longer range or sync.
            </p>
          ) : (
            <>
              <PeriodStats bars={history.bars} basis={basis} />
              <Card
                title="Price history"
                aside={
                  <span className="text-xs text-slate-500">
                    {formatNumber(history.count)} bars
                    {history.served_from_cache ? ' · from cache' : ''}
                  </span>
                }
              >
                <PriceChart bars={history.bars} basis={basis} />
              </Card>
              <Card title="Recent bars">
                <RecentBarsTable bars={history.bars} />
              </Card>
            </>
          )}

          <Card title="Synchronisation">
            <SyncControl symbol={history.symbol} provider={provider} />
          </Card>
        </>
      )}

      {status.data && <DataQualityPanel status={status.data} />}
    </div>
  )
}
