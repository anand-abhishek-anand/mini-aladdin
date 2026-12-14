import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useParams } from 'react-router'

import type { ApiError } from '../../api/client'
import { downloadReport, getReportContents, type ReportFormat } from '../../api/reports'
import { Card } from '../../components/Card'
import { ErrorText } from '../../components/forms'
import type { ReportContents } from '../../types/api'
import { formatDateTimeIST } from '../../utils/format'

const FORMATS: { key: ReportFormat; label: string; hint: string }[] = [
  { key: 'pdf', label: 'PDF', hint: 'To read or print, with charts.' },
  { key: 'xlsx', label: 'Excel', hint: 'One sheet per table, with daily values and transactions.' },
  { key: 'csv', label: 'CSV files', hint: 'A zip with one file per table, at full precision.' },
]

export function ReportPage() {
  const { portfolioId = '' } = useParams()
  const contents = useQuery<ReportContents, ApiError>({
    queryKey: ['portfolios', portfolioId, 'report'],
    queryFn: () => getReportContents(portfolioId),
    staleTime: 0, // a run made on another page changes it
  })
  const download = useMutation<void, ApiError, ReportFormat>({
    mutationFn: (format) => downloadReport(portfolioId, format),
  })

  return (
    <div className="space-y-6">
      <header>
        <Link to={`/portfolios/${portfolioId}`} className="text-xs text-slate-500 hover:underline">
          ← {contents.data?.portfolio_name ?? 'Portfolio'}
        </Link>
        <h1 className="mt-1 text-2xl font-semibold text-slate-900">Report</h1>
      </header>
      <ErrorText error={contents.error} />
      {contents.data && (
        <>
          <Card title="Download">
            <div className="grid gap-3 sm:grid-cols-3">
              {FORMATS.map((f) => (
                <button
                  key={f.key}
                  type="button"
                  disabled={download.isPending}
                  onClick={() => download.mutate(f.key)}
                  className="rounded-lg border border-slate-300 p-4 text-left hover:border-brand-500 hover:bg-slate-50 focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:outline-none disabled:opacity-60"
                >
                  <span className="block font-medium text-slate-900">
                    {download.isPending && download.variables === f.key ? 'Preparing…' : f.label}
                  </span>
                  <span className="mt-1 block text-xs text-slate-500">{f.hint}</span>
                </button>
              ))}
            </div>
            <div className="mt-3" aria-live="polite">
              <ErrorText error={download.error} />
              {download.isSuccess && <p className="text-sm text-emerald-700">✓ Downloaded.</p>}
            </div>
          </Card>
          <Card title="What is in it">
            <ul className="divide-y divide-slate-100">
              {contents.data.sections.map((s) => (
                <li key={s.key} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 py-2.5">
                  <span aria-hidden className={s.included ? 'text-emerald-700' : 'text-slate-400'}>
                    {s.included ? '✓' : '–'}
                  </span>
                  <span className="text-sm font-medium text-slate-900">{s.title}</span>
                  <span className="text-xs text-slate-500">
                    {s.detail}
                    {s.created_at && ` of ${formatDateTimeIST(s.created_at)}`}
                  </span>
                  <Link
                    to={s.link}
                    className="ml-auto text-xs font-medium text-brand-600 hover:underline"
                  >
                    {s.included ? 'Open' : 'Go there'}
                    <span className="sr-only">: {s.title}</span>
                  </Link>
                  {s.outdated && (
                    <p className="basis-full pl-5 text-xs text-amber-900">
                      ⚠ Made before your latest transactions. Run it again for current figures.
                    </p>
                  )}
                </li>
              ))}
            </ul>
            <p className="mt-3 text-xs text-slate-500">
              Risk, stress and optimisation use your latest saved run, with its date and settings. A
              section without a run is named in the report as missing.
            </p>
          </Card>
        </>
      )}
    </div>
  )
}
