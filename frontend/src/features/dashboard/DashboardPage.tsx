import { useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { Link } from 'react-router'

import type { ApiError } from '../../api/client'
import { getDashboard } from '../../api/reports'
import { ErrorText } from '../../components/forms'
import { Pnl } from '../../components/Pnl'
import { Tile } from '../../components/Tile'
import type { Dashboard, DashboardPortfolio } from '../../types/api'
import { formatDate, formatDateTimeIST, formatINR, formatPercent } from '../../utils/format'

const PAGES = [
  { path: 'performance', label: 'Performance' },
  { path: 'risk', label: 'Risk' },
  { path: 'optimization', label: 'Optimise' },
  { path: 'report', label: 'Report' },
] as const

/** Only the shape of the value over time: no axis, the figures beside it carry the numbers. */
function Trend({ values }: { values: number[] }) {
  if (values.length < 2) return null
  const low = Math.min(...values)
  const span = Math.max(...values) - low || 1
  const points = values
    .map((v, i) => `${(i / (values.length - 1)) * 100},${27 - ((v - low) / span) * 24}`)
    .join(' ')
  return (
    <svg
      viewBox="0 0 100 30"
      preserveAspectRatio="none"
      className="my-3 h-10 w-full"
      role="img"
      aria-label="Total value over time"
    >
      <polyline
        points={points}
        fill="none"
        stroke="var(--chart-blue)"
        strokeWidth="2"
        vectorEffect="non-scaling-stroke"
        strokeLinejoin="round"
      />
    </svg>
  )
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <dt className="text-slate-500">{label}</dt>
      <dd className="figure text-right text-slate-900">{children}</dd>
    </div>
  )
}

function Figures({ p }: { p: DashboardPortfolio }) {
  return (
    <>
      <p className="figure mt-2 text-2xl font-semibold text-slate-900">
        {p.total_value === null ? 'Value unknown' : formatINR(Number(p.total_value))}
      </p>
      <p className="text-sm">
        <Pnl value={p.total_pnl} />
      </p>
      <Trend values={p.trend} />
      <dl className="space-y-1.5 text-sm">
        {p.return_since_start !== null && p.since && (
          <Row label={`Return since ${formatDate(p.since)}`}>
            {formatPercent(p.return_since_start)}
          </Row>
        )}
        {p.benchmark_return !== null && (
          <Row label={p.benchmark_name ?? 'Benchmark'}>{formatPercent(p.benchmark_return)}</Row>
        )}
        {p.var ? (
          <Row label={`${(p.var.confidence * 100).toFixed(0)}% ${p.var.horizon_days}-day VaR`}>
            {formatINR(Number(p.var.amount))}{' '}
            <span className="text-slate-500">({(p.var.share * 100).toFixed(2)}%)</span>
            <span className="block text-xs text-slate-500">
              {formatDateTimeIST(p.var.created_at)}
              {p.var.outdated && ', before your latest transactions'}
            </span>
          </Row>
        ) : (
          <Row label="Value at Risk">
            <Link to={`/portfolios/${p.id}/risk`} className="text-brand-600 hover:underline">
              Not run yet
            </Link>
          </Row>
        )}
      </dl>
    </>
  )
}

function PortfolioCard({ p }: { p: DashboardPortfolio }) {
  const empty = p.transactions === 0
  return (
    <section
      aria-label={p.name}
      className="flex flex-col rounded-xl border border-slate-200 bg-surface p-5 shadow-sm"
    >
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="min-w-0 font-semibold break-words text-slate-900">
          <Link to={`/portfolios/${p.id}`} className="hover:underline">
            {p.name}
          </Link>
        </h2>
        <span className="shrink-0 text-xs text-slate-500">
          {p.holdings} {p.holdings === 1 ? 'holding' : 'holdings'}
        </span>
      </div>
      {empty ? (
        <p className="mt-3 text-sm text-slate-600">
          Empty.{' '}
          <Link to={`/portfolios/${p.id}`} className="font-medium text-brand-600 hover:underline">
            Record a deposit
          </Link>{' '}
          to start.
        </p>
      ) : (
        <Figures p={p} />
      )}
      {p.warnings.length > 0 && (
        <ul className="mt-3 space-y-1 rounded-lg bg-amber-50 p-2.5 text-xs text-amber-900">
          {p.warnings.map((w) => (
            <li key={w}>
              <span aria-hidden>⚠ </span>
              {w}
            </li>
          ))}
        </ul>
      )}
      {!empty && (
        <nav
          aria-label={`${p.name} pages`}
          className="mt-auto flex flex-wrap gap-x-4 gap-y-1 pt-4 text-sm font-medium"
        >
          {PAGES.map((page) => (
            <Link
              key={page.path}
              to={`/portfolios/${p.id}/${page.path}`}
              className="text-brand-600 hover:underline"
            >
              {page.label}
            </Link>
          ))}
        </nav>
      )}
    </section>
  )
}

function Totals({ totals }: { totals: Dashboard['totals'] }) {
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        <Tile label="Total value">
          {totals.total_value === null ? 'Unknown' : formatINR(Number(totals.total_value))}
        </Tile>
        <Tile label="Total profit">
          <Pnl value={totals.total_pnl} />
        </Tile>
        <Tile label="Cash">{formatINR(Number(totals.cash))}</Tile>
        <Tile label="Money paid in, net">{formatINR(Number(totals.net_contributions))}</Tile>
      </div>
      {totals.unvalued.length > 0 && (
        <p
          role="note"
          className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900"
        >
          <span aria-hidden>⚠ </span>No combined value: a holding in {totals.unvalued.join(', ')}{' '}
          has no stored price. Leaving it out would look like a loss.
        </p>
      )}
    </div>
  )
}

export function DashboardPage() {
  const dashboard = useQuery<Dashboard, ApiError>({
    // Under 'portfolios', so recording a transaction refreshes it too.
    queryKey: ['portfolios', 'dashboard'],
    queryFn: getDashboard,
    staleTime: 0, // price syncs and risk runs on other pages change it
  })
  const data = dashboard.data
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-slate-900">Dashboard</h1>
      {dashboard.isPending && (
        <p className="animate-pulse text-sm text-slate-500">Adding up your portfolios…</p>
      )}
      <ErrorText error={dashboard.error} />
      {data && data.portfolios.length === 0 && (
        <p className="rounded-xl border border-dashed border-slate-300 bg-surface p-8 text-center text-sm text-slate-600">
          No portfolios yet.{' '}
          <Link to="/portfolios" className="font-medium text-brand-600 hover:underline">
            Create your first one
          </Link>
          .
        </p>
      )}
      {data && data.portfolios.length > 0 && (
        <>
          <Totals totals={data.totals} />
          <div className="grid gap-4 lg:grid-cols-2">
            {data.portfolios.map((p) => (
              <PortfolioCard key={p.id} p={p} />
            ))}
          </div>
          <p className="text-xs text-slate-500">
            Returns are time-weighted: deposits and withdrawals do not change them. VaR comes from
            your last saved run.
          </p>
        </>
      )}
    </div>
  )
}
