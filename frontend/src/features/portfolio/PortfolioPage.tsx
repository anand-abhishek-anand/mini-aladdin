import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useParams } from 'react-router'

import type { ApiError } from '../../api/client'
import { downloadLedger } from '../../api/reports'
import { Card } from '../../components/Card'
import { ErrorText } from '../../components/forms'
import { Pnl } from '../../components/Pnl'
import { Tile } from '../../components/Tile'
import type { Holding, PortfolioSummary, Transaction } from '../../types/api'
import { formatDate, formatINR, formatNumber, formatPercent } from '../../utils/format'
import { TransactionForm } from './TransactionForm'
import {
  usePortfolio,
  useReconcile,
  useReverseTransaction,
  useSummary,
  useTransactions,
} from './usePortfolios'

const num = (value: string | null | undefined) => (value == null ? null : Number(value))
const inr = (value: string | null | undefined) => {
  const n = num(value)
  return n === null ? '—' : formatINR(n)
}

function SummaryTiles({ summary }: { summary: PortfolioSummary }) {
  return (
    <div className="space-y-3">
      {summary.missing_prices.length > 0 && (
        <p
          role="note"
          className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900"
        >
          <span aria-hidden>⚠ </span>No stored {summary.price_source} price for{' '}
          {summary.missing_prices.join(', ')}. Market value and P&amp;L are not shown rather than
          guessed. Sync the instrument under Market data.
        </p>
      )}
      {summary.prices_synthetic && (
        <p
          role="note"
          className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900"
        >
          <strong>⚠ Valued with synthetic demo prices.</strong> These values are not real.
        </p>
      )}
      <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        <Tile
          label="Total value"
          sub={
            summary.oldest_price_date
              ? `prices as of ${formatDate(summary.oldest_price_date)}`
              : undefined
          }
        >
          {inr(summary.total_value)}
        </Tile>
        <Tile label="Cash">{inr(summary.cash)}</Tile>
        <Tile label="Invested (cost)">{inr(summary.invested_cost)}</Tile>
        <Tile label="Market value">{inr(summary.market_value)}</Tile>
        <Tile label="Unrealized P&L">
          <Pnl value={summary.unrealized_pnl} />
        </Tile>
        <Tile label="Realized P&L">
          <Pnl value={summary.realized_pnl} />
        </Tile>
        <Tile label="Dividends (net)">{inr(summary.dividends)}</Tile>
        <Tile label="Total P&L" sub={`on ${inr(summary.net_contributions)} net deposits`}>
          <Pnl value={summary.total_pnl} />
        </Tile>
      </div>
    </div>
  )
}

function HoldingsTable({ rows, closed = false }: { rows: Holding[]; closed?: boolean }) {
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-xs text-slate-500">
          <tr>
            <th scope="col" className="py-2 pr-3 font-medium">
              Instrument
            </th>
            {!closed && (
              <th scope="col" className="py-2 pr-3 text-right font-medium">
                Qty
              </th>
            )}
            {!closed && (
              <th scope="col" className="py-2 pr-3 text-right font-medium">
                Avg cost
              </th>
            )}
            {!closed && (
              <th scope="col" className="py-2 pr-3 text-right font-medium">
                Last price
              </th>
            )}
            {!closed && (
              <th scope="col" className="py-2 pr-3 text-right font-medium">
                Market value
              </th>
            )}
            {!closed && (
              <th scope="col" className="py-2 pr-3 text-right font-medium">
                Unrealized
              </th>
            )}
            {!closed && (
              <th scope="col" className="py-2 pr-3 text-right font-medium">
                Weight
              </th>
            )}
            <th scope="col" className="py-2 pr-3 text-right font-medium">
              Realized
            </th>
            <th scope="col" className="py-2 text-right font-medium">
              Dividends
            </th>
          </tr>
        </thead>
        <tbody className="figure text-slate-700">
          {rows.map((h) => (
            <tr key={h.symbol} className="border-t border-slate-100">
              <td className="py-2 pr-3">
                <Link
                  to={`/market/${encodeURIComponent(h.symbol)}`}
                  className="font-mono font-medium text-slate-900 hover:underline"
                >
                  {h.symbol}
                </Link>
                <span className="block text-xs text-slate-500">{h.name}</span>
              </td>
              {!closed && (
                <td className="py-2 pr-3 text-right">{formatNumber(Number(h.quantity))}</td>
              )}
              {!closed && <td className="py-2 pr-3 text-right">{inr(h.average_cost)}</td>}
              {!closed && (
                <td className="py-2 pr-3 text-right">
                  {inr(h.last_price)}
                  {h.price_date && (
                    <span className="block text-xs text-slate-400">{formatDate(h.price_date)}</span>
                  )}
                </td>
              )}
              {!closed && <td className="py-2 pr-3 text-right">{inr(h.market_value)}</td>}
              {!closed && (
                <td className="py-2 pr-3 text-right">
                  <Pnl value={h.unrealized_pnl} pct={h.unrealized_pct} />
                </td>
              )}
              {!closed && (
                <td className="py-2 pr-3 text-right">
                  {h.weight ? formatPercent(Number(h.weight), 1) : '—'}
                </td>
              )}
              <td className="py-2 pr-3 text-right">
                <Pnl value={h.realized_pnl} />
              </td>
              <td className="py-2 text-right">{inr(h.dividends)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function ReverseControl({ portfolioId, txn }: { portfolioId: string; txn: Transaction }) {
  const reverse = useReverseTransaction(portfolioId)
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState('')

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="text-xs font-medium text-slate-600 underline-offset-2 hover:text-rose-700 hover:underline"
        aria-label={`Reverse ${txn.txn_type.toLowerCase()} of ${formatDate(txn.trade_date)}`}
      >
        Reverse
      </button>
    )
  }
  return (
    <form
      className="flex flex-col items-end gap-1"
      onSubmit={(event) => {
        event.preventDefault()
        reverse.mutate({ transactionId: txn.id, reason }, { onSuccess: () => setOpen(false) })
      }}
    >
      <input
        required
        minLength={3}
        autoFocus
        value={reason}
        onChange={(event) => setReason(event.target.value)}
        placeholder="Reason"
        aria-label="Reason for reversal"
        className="w-40 rounded border border-slate-300 px-2 py-1 text-xs"
      />
      <span className="flex gap-2">
        <button
          type="submit"
          disabled={reverse.isPending}
          className="text-xs font-medium text-rose-700"
        >
          Confirm reversal
        </button>
        <button type="button" onClick={() => setOpen(false)} className="text-xs text-slate-500">
          Cancel
        </button>
      </span>
      {reverse.isError && (
        <span role="alert" className="max-w-xs text-right text-xs text-rose-700">
          {reverse.error.message}
        </span>
      )}
    </form>
  )
}

function describe(t: Transaction): string {
  switch (t.txn_type) {
    case 'BUY':
    case 'SELL':
      return `${formatNumber(Number(t.quantity))} @ ${inr(t.price)}`
    case 'SPLIT_ADJUSTMENT':
      return `× ${formatNumber(Number(t.split_ratio))} shares`
    default:
      return inr(t.gross_amount)
  }
}

function TransactionsTable({ portfolioId, rows }: { portfolioId: string; rows: Transaction[] }) {
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-xs text-slate-500">
          <tr>
            <th scope="col" className="py-2 pr-3 font-medium">
              Date
            </th>
            <th scope="col" className="py-2 pr-3 font-medium">
              Type
            </th>
            <th scope="col" className="py-2 pr-3 font-medium">
              Instrument
            </th>
            <th scope="col" className="py-2 pr-3 font-medium">
              Details
            </th>
            <th scope="col" className="py-2 pr-3 text-right font-medium">
              Charges
            </th>
            <th scope="col" className="py-2 pr-3 text-right font-medium">
              Cash effect
            </th>
            <th scope="col" className="py-2 text-right font-medium">
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody className="figure text-slate-700">
          {rows.map((t) => {
            const inactive = t.status === 'REVERSED' || t.reverses_transaction_id !== null
            return (
              <tr
                key={t.id}
                className={`border-t border-slate-100 align-top ${inactive ? 'text-slate-400' : ''}`}
              >
                <td className="py-2 pr-3 whitespace-nowrap">{formatDate(t.trade_date)}</td>
                <td className="py-2 pr-3">
                  {t.txn_type.replace('_ADJUSTMENT', '').toLowerCase()}
                  {t.status === 'REVERSED' && <span className="block text-xs">reversed</span>}
                  {t.reverses_transaction_id && (
                    <span className="block text-xs">reversal entry</span>
                  )}
                </td>
                <td className="py-2 pr-3 font-mono">{t.symbol ?? '—'}</td>
                <td className={`py-2 pr-3 ${inactive ? 'line-through' : ''}`}>
                  {describe(t)}
                  {t.notes && (
                    <span className="block text-xs text-slate-500 no-underline">{t.notes}</span>
                  )}
                </td>
                <td className="py-2 pr-3 text-right">
                  {Number(t.fees) + Number(t.taxes)
                    ? inr(String(Number(t.fees) + Number(t.taxes)))
                    : '—'}
                </td>
                <td className="py-2 pr-3 text-right">
                  {Number(t.net_cash_amount) === 0 ? '—' : <Pnl value={t.net_cash_amount} />}
                </td>
                <td className="py-2 text-right">
                  {!inactive && <ReverseControl portfolioId={portfolioId} txn={t} />}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function ReconcileBadge({ portfolioId }: { portfolioId: string }) {
  const check = useReconcile(portfolioId)
  if (!check.data) return null
  return check.data.ok ? (
    <span
      className="text-xs text-emerald-700"
      title="Cash and holdings match a full replay of the ledger"
    >
      <span aria-hidden>✓ </span>Ledger reconciled
    </span>
  ) : (
    <span role="alert" className="text-xs text-rose-700">
      <span aria-hidden>✕ </span>Reconciliation failed: {check.data.differences.join('; ')}
    </span>
  )
}

export function PortfolioPage() {
  const { portfolioId = '' } = useParams()
  const portfolio = usePortfolio(portfolioId)
  const summary = useSummary(portfolioId)
  const transactions = useTransactions(portfolioId)
  const ledger = useMutation<void, ApiError>({ mutationFn: () => downloadLedger(portfolioId) })

  if (portfolio.isError) {
    return (
      <div className="py-12 text-center">
        <p role="alert" className="text-slate-700">
          {portfolio.error.message}
        </p>
        <Link to="/portfolios" className="mt-4 inline-block text-sm text-brand-600 hover:underline">
          Back to portfolios
        </Link>
      </div>
    )
  }
  if (!portfolio.data)
    return <p className="animate-pulse text-sm text-slate-500">Loading portfolio…</p>

  const p = portfolio.data
  const archived = p.status === 'ARCHIVED'
  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link to="/portfolios" className="text-xs text-slate-500 hover:underline">
            ← Portfolios
          </Link>
          <h1 className="mt-1 text-2xl font-semibold text-slate-900">
            {p.name}
            {archived && (
              <span className="ml-2 align-middle text-sm font-normal text-slate-500">
                (archived)
              </span>
            )}
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            {p.benchmark_code ? `Benchmark ${p.benchmark_code}` : 'No benchmark'} · average-cost
            basis · {p.base_currency}
          </p>
        </div>
        {p.transaction_count > 0 && (
          <div className="flex flex-wrap items-center gap-3">
            <ReconcileBadge portfolioId={p.id} />
            <Link
              to={`/portfolios/${p.id}/performance`}
              className="rounded-lg border border-slate-300 bg-surface px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:outline-none"
            >
              Performance &amp; analytics →
            </Link>
            <Link
              to={`/portfolios/${p.id}/risk`}
              className="rounded-lg border border-slate-300 bg-surface px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:outline-none"
            >
              Risk &amp; stress tests →
            </Link>
            <Link
              to={`/portfolios/${p.id}/optimization`}
              className="rounded-lg border border-slate-300 bg-surface px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:outline-none"
            >
              Optimise →
            </Link>
            <Link
              to={`/portfolios/${p.id}/report`}
              className="rounded-lg border border-slate-300 bg-surface px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:outline-none"
            >
              Report →
            </Link>
          </div>
        )}
      </header>

      {summary.isError && (
        <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">
          {summary.error.message}
        </p>
      )}
      {summary.data && <SummaryTiles summary={summary.data} />}

      {summary.data && summary.data.holdings.length > 0 && (
        <Card title="Holdings">
          <HoldingsTable rows={summary.data.holdings} />
        </Card>
      )}

      {!archived && <TransactionForm portfolioId={p.id} />}

      <Card
        title="Transactions"
        aside={
          <span className="text-right text-xs text-slate-500">
            {transactions.data?.total ?? 0} entries · newest first
            {p.transaction_count > 0 && (
              <button
                type="button"
                disabled={ledger.isPending}
                onClick={() => ledger.mutate()}
                className="ml-3 font-medium text-brand-600 hover:underline disabled:opacity-60"
              >
                Download CSV
              </button>
            )}
          </span>
        }
      >
        <ErrorText error={ledger.error} />
        {transactions.data && transactions.data.items.length > 0 ? (
          <TransactionsTable portfolioId={p.id} rows={transactions.data.items} />
        ) : (
          <p className="text-sm text-slate-500">No transactions yet. Start with a deposit.</p>
        )}
      </Card>

      {summary.data && summary.data.closed_positions.length > 0 && (
        <Card title="Closed positions">
          <HoldingsTable rows={summary.data.closed_positions} closed />
        </Card>
      )}
    </div>
  )
}
