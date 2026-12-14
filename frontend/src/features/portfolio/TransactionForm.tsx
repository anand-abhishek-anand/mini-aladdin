import { type FormEvent, useState } from 'react'

import { Card } from '../../components/Card'
import type { TransactionInput, TransactionType } from '../../types/api'
import { formatDate, formatINR } from '../../utils/format'
import { useInstrumentSearch } from '../market/useMarketData'
import { useCreateTransaction } from './usePortfolios'

type FieldName = 'symbol' | 'quantity' | 'price' | 'amount' | 'split_ratio' | 'fees' | 'taxes'

/** Mirrors the backend's rules: which inputs each transaction type takes. */
const FIELDS: Record<TransactionType, FieldName[]> = {
  DEPOSIT: ['amount'],
  WITHDRAWAL: ['amount'],
  BUY: ['symbol', 'quantity', 'price', 'fees', 'taxes'],
  SELL: ['symbol', 'quantity', 'price', 'fees', 'taxes'],
  DIVIDEND: ['symbol', 'amount', 'taxes'],
  SPLIT_ADJUSTMENT: ['symbol', 'split_ratio'],
}
const OPTIONAL: FieldName[] = ['fees', 'taxes']

const TYPE_LABELS: Record<TransactionType, string> = {
  DEPOSIT: 'Deposit cash',
  WITHDRAWAL: 'Withdraw cash',
  BUY: 'Buy',
  SELL: 'Sell',
  DIVIDEND: 'Dividend received',
  SPLIT_ADJUSTMENT: 'Split / bonus',
}

const LABELS: Record<FieldName, string> = {
  symbol: 'Symbol',
  quantity: 'Quantity',
  price: 'Price (₹)',
  amount: 'Amount (₹)',
  split_ratio: 'New shares per old share',
  fees: 'Fees (₹)',
  taxes: 'Taxes (₹)',
}

const HINTS: Partial<Record<FieldName, string>> = {
  fees: 'Brokerage, exchange charges, GST',
  taxes: 'STT and stamp duty (for a dividend: TDS deducted)',
  split_ratio: '1:2 split → 2 · 1:1 bonus → 2 · 5:1 consolidation → 0.2',
  amount: 'For a dividend: the gross amount before TDS',
}

const todayIso = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })

function cashPreview(type: TransactionType, v: Partial<Record<FieldName, string>>): number | null {
  const n = (key: FieldName) => Number(v[key] || 0)
  switch (type) {
    case 'BUY':
      return -(n('quantity') * n('price') + n('fees') + n('taxes'))
    case 'SELL':
      return n('quantity') * n('price') - n('fees') - n('taxes')
    case 'DEPOSIT':
      return n('amount')
    case 'WITHDRAWAL':
      return -n('amount')
    case 'DIVIDEND':
      return n('amount') - n('taxes')
    default:
      return null
  }
}

function SymbolInput({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const search = useInstrumentSearch(value)
  return (
    <>
      <input
        id="txn-symbol"
        list="txn-symbol-options"
        required
        value={value}
        onChange={(event) => onChange(event.target.value.toUpperCase())}
        placeholder="RELIANCE.NS"
        autoComplete="off"
        className="mt-1 block w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-sm"
      />
      <datalist id="txn-symbol-options">
        {search.data?.items.slice(0, 20).map((item) => (
          <option key={item.symbol} value={item.symbol}>
            {item.name}
          </option>
        ))}
      </datalist>
    </>
  )
}

export function TransactionForm({ portfolioId }: { portfolioId: string }) {
  const create = useCreateTransaction(portfolioId)
  const [type, setType] = useState<TransactionType>('DEPOSIT')
  const [tradeDate, setTradeDate] = useState(todayIso)
  const [values, setValues] = useState<Partial<Record<FieldName, string>>>({})
  const [notes, setNotes] = useState('')

  const fields = FIELDS[type]
  const preview = cashPreview(type, values)
  const set = (key: FieldName) => (value: string) => setValues((old) => ({ ...old, [key]: value }))

  function onSubmit(event: FormEvent) {
    event.preventDefault()
    const body: TransactionInput = { txn_type: type, trade_date: tradeDate }
    for (const key of fields) {
      const value = values[key]?.trim()
      if (value) body[key] = value // strings, not numbers: "0.1" must stay exactly 0.1
    }
    if (notes.trim()) body.notes = notes.trim()
    create.mutate(body, { onSuccess: () => setValues({}) })
  }

  const error = create.error
  const errorDate = error?.details.trade_date
  return (
    <Card title="Record a transaction">
      <form onSubmit={onSubmit} className="space-y-4" aria-label="Record a transaction">
        <div className="grid gap-3 sm:grid-cols-3">
          <label className="text-sm font-medium text-slate-700">
            Type
            <select
              value={type}
              onChange={(event) => {
                setType(event.target.value as TransactionType)
                create.reset()
              }}
              className="mt-1 block w-full rounded-lg border border-slate-300 bg-surface px-3 py-2 text-sm"
            >
              {(Object.keys(TYPE_LABELS) as TransactionType[]).map((t) => (
                <option key={t} value={t}>
                  {TYPE_LABELS[t]}
                </option>
              ))}
            </select>
          </label>
          <label className="text-sm font-medium text-slate-700">
            Trade date
            <input
              type="date"
              required
              max={todayIso()}
              value={tradeDate}
              onChange={(event) => setTradeDate(event.target.value)}
              className="mt-1 block w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </label>
          {fields.map((key) =>
            key === 'symbol' ? (
              <div key={key} className="text-sm font-medium text-slate-700">
                <label htmlFor="txn-symbol">{LABELS.symbol}</label>
                <SymbolInput value={values.symbol ?? ''} onChange={set('symbol')} />
              </div>
            ) : (
              <div key={key} className="text-sm font-medium text-slate-700">
                <label htmlFor={`txn-${key}`}>
                  {LABELS[key]}
                  {OPTIONAL.includes(key) && (
                    <span className="font-normal text-slate-400"> (optional)</span>
                  )}
                </label>
                <input
                  id={`txn-${key}`}
                  inputMode="decimal"
                  pattern="[0-9]*[.]?[0-9]*"
                  required={!OPTIONAL.includes(key)}
                  value={values[key] ?? ''}
                  onChange={(event) => set(key)(event.target.value)}
                  aria-describedby={HINTS[key] ? `txn-${key}-hint` : undefined}
                  className="figure mt-1 block w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
                {HINTS[key] && (
                  <span
                    id={`txn-${key}-hint`}
                    className="mt-0.5 block text-xs font-normal text-slate-500"
                  >
                    {HINTS[key]}
                  </span>
                )}
              </div>
            ),
          )}
        </div>
        <label className="block text-sm font-medium text-slate-700">
          Notes <span className="font-normal text-slate-400">(optional)</span>
          <input
            value={notes}
            maxLength={1000}
            onChange={(event) => setNotes(event.target.value)}
            className="mt-1 block w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
        </label>

        <div className="flex flex-wrap items-center gap-4">
          <button
            type="submit"
            disabled={create.isPending}
            className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-on-ink hover:bg-slate-700 disabled:opacity-60"
          >
            {create.isPending ? 'Saving…' : 'Save transaction'}
          </button>
          {preview !== null && Number.isFinite(preview) && preview !== 0 && (
            <span className="figure text-sm text-slate-600">
              Cash effect: {preview > 0 ? '+' : '−'}
              {formatINR(Math.abs(preview))}
            </span>
          )}
        </div>

        <div aria-live="polite">
          {create.isSuccess && (
            <div className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">
              <span aria-hidden>✓ </span>Recorded {create.data.transaction.txn_type.toLowerCase()}
              {create.data.transaction.symbol ? ` ${create.data.transaction.symbol}` : ''} on{' '}
              {formatDate(create.data.transaction.trade_date)}.
              {create.data.warnings.map((warning) => (
                <p key={warning} className="mt-1 text-amber-800">
                  <span aria-hidden>⚠ </span>
                  {warning}
                </p>
              ))}
            </div>
          )}
        </div>
        {error && (
          <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">
            {error.message}
            {typeof errorDate === 'string' && error.code !== 'FUTURE_TRADE_DATE' && (
              <span className="mt-1 block text-xs">
                The ledger must be valid on every date; the problem appears on{' '}
                {formatDate(errorDate)}.
              </span>
            )}
          </p>
        )}
      </form>
    </Card>
  )
}
