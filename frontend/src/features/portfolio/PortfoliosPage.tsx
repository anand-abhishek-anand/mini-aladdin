import { type FormEvent, useState } from 'react'
import { Link } from 'react-router'

import { Card } from '../../components/Card'
import { formatDate } from '../../utils/format'
import { useBenchmarks, useCreatePortfolio, usePortfolios } from './usePortfolios'

function CreatePortfolioForm() {
  const benchmarks = useBenchmarks()
  const create = useCreatePortfolio()
  const [name, setName] = useState('')
  const [benchmark, setBenchmark] = useState('NIFTY50')

  function onSubmit(event: FormEvent) {
    event.preventDefault()
    create.mutate({ name, benchmark_code: benchmark || null }, { onSuccess: () => setName('') })
  }

  return (
    <Card title="New portfolio">
      <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-3">
        <label className="min-w-56 flex-1 text-sm font-medium text-slate-700">
          Name
          <input
            required
            maxLength={120}
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="e.g. Long-term India"
            className="mt-1 block w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
        </label>
        <label className="text-sm font-medium text-slate-700">
          Benchmark
          <select
            value={benchmark}
            onChange={(event) => setBenchmark(event.target.value)}
            className="mt-1 block rounded-lg border border-slate-300 bg-surface px-3 py-2 text-sm"
          >
            {benchmarks.data?.map((b) => (
              <option key={b.code} value={b.code}>
                {b.name}
              </option>
            ))}
            <option value="">None</option>
          </select>
        </label>
        <button
          type="submit"
          disabled={create.isPending}
          className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-on-ink hover:bg-slate-700 disabled:opacity-60"
        >
          Create
        </button>
      </form>
      {create.isError && (
        <p role="alert" className="mt-3 text-sm text-rose-700">
          {create.error.message}
        </p>
      )}
    </Card>
  )
}

export function PortfoliosPage() {
  const portfolios = usePortfolios()

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-slate-900">Portfolios</h1>
      {portfolios.isError && (
        <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">
          {portfolios.error.message}
        </p>
      )}
      {portfolios.data?.length === 0 && (
        <p className="rounded-xl border border-dashed border-slate-300 bg-surface p-8 text-center text-sm text-slate-600">
          No portfolios yet. Create one below, then record a deposit and your first trade.
        </p>
      )}
      <ul className="grid gap-4 md:grid-cols-2">
        {portfolios.data?.map((p) => (
          <li key={p.id}>
            <Link
              to={`/portfolios/${p.id}`}
              className="block rounded-xl border border-slate-200 bg-surface p-5 shadow-sm transition hover:border-brand-500 focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:outline-none"
            >
              <p className="font-semibold text-slate-900">{p.name}</p>
              <p className="mt-1 text-xs text-slate-500">
                {p.transaction_count} transaction
                {p.transaction_count === 1 ? '' : 's'}
                {p.benchmark_code ? ` · vs ${p.benchmark_code}` : ''}
                {p.inception_date ? ` · since ${formatDate(p.inception_date)}` : ''}
              </p>
            </Link>
          </li>
        ))}
      </ul>
      <CreatePortfolioForm />
    </div>
  )
}
