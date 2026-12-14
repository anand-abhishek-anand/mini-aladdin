import { Card } from '../../components/Card'
import type { DataStatus, SyncRun } from '../../types/api'
import { formatDate, formatDateTimeIST, formatNumber } from '../../utils/format'

const SEVERITY_STYLE = {
  ERROR: 'text-rose-700',
  WARNING: 'text-amber-800',
  INFO: 'text-slate-600',
} as const

function RunStatus({ run }: { run: SyncRun }) {
  const ok = run.status === 'SUCCEEDED'
  return (
    <span className={ok ? 'text-emerald-700' : run.status === 'FAILED' ? 'text-rose-700' : ''}>
      <span aria-hidden>{ok ? '✓ ' : run.status === 'FAILED' ? '✕ ' : '… '}</span>
      {run.status.toLowerCase()}
    </span>
  )
}

export function DataQualityPanel({ status }: { status: DataStatus }) {
  const quality = status.quality
  const issues = quality.issues ?? []
  const counts = Object.entries(quality.counts_by_code ?? {})

  return (
    <div className="grid gap-6 xl:grid-cols-2">
      <Card title="Data quality (stored bars)">
        {quality.note ? (
          <p className="text-sm text-slate-500">{quality.note}</p>
        ) : (
          <div className="space-y-3 text-sm">
            <p className="text-slate-600">
              Checked {formatNumber(quality.rows_received ?? 0)} bars against the{' '}
              {quality.calendar_source === 'benchmark'
                ? 'NIFTY 50 trading calendar'
                : 'weekday calendar (exchange holidays appear as gaps)'}
              .
            </p>
            {counts.length === 0 ? (
              <p className="text-emerald-700">
                <span aria-hidden>✓ </span>No issues found.
              </p>
            ) : (
              <ul className="flex flex-wrap gap-2">
                {counts.map(([code, count]) => (
                  <li
                    key={code}
                    className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-xs text-slate-700"
                  >
                    {code} × {count}
                  </li>
                ))}
              </ul>
            )}
            {(quality.missing_dates_count ?? 0) > 0 && (
              <p className="text-slate-600">
                {quality.missing_dates_count} expected trading day(s) without a bar, e.g.{' '}
                {(quality.missing_dates_sample ?? []).slice(0, 3).map(formatDate).join(', ')}.
              </p>
            )}
            {issues.length > 0 && (
              <ul className="max-h-48 space-y-1 overflow-y-auto text-xs">
                {issues.slice(0, 20).map((issue, i) => (
                  <li
                    key={`${issue.code}-${issue.trade_date}-${i}`}
                    className={SEVERITY_STYLE[issue.severity]}
                  >
                    <span className="font-medium">{issue.severity}</span>
                    {issue.trade_date ? ` · ${formatDate(issue.trade_date)}` : ''} · {issue.message}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
        {status.coverage.length > 0 && (
          <table className="mt-4 w-full text-left text-xs">
            <caption className="mb-1 text-left text-slate-500">Stored data by source</caption>
            <thead className="text-slate-500">
              <tr>
                <th className="py-1 font-medium">Source</th>
                <th className="py-1 font-medium">Bars</th>
                <th className="py-1 font-medium">From</th>
                <th className="py-1 font-medium">To</th>
              </tr>
            </thead>
            <tbody className="figure text-slate-700">
              {status.coverage.map((c) => (
                <tr key={c.source} className="border-t border-slate-100">
                  <td className="py-1">
                    {c.source}
                    {c.is_synthetic && <span className="ml-1 text-amber-800">(synthetic)</span>}
                  </td>
                  <td className="py-1">{formatNumber(c.bar_count)}</td>
                  <td className="py-1">{formatDate(c.first_date)}</td>
                  <td className="py-1">{formatDate(c.last_date)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <Card title="Recent sync runs">
        {status.recent_runs.length === 0 ? (
          <p className="text-sm text-slate-500">This instrument has never been synced.</p>
        ) : (
          <table className="w-full text-left text-xs">
            <thead className="text-slate-500">
              <tr>
                <th className="py-1 font-medium">Started</th>
                <th className="py-1 font-medium">Provider</th>
                <th className="py-1 font-medium">Status</th>
                <th className="py-1 font-medium" title="new / updated / rejected">
                  Rows +/~/✕
                </th>
              </tr>
            </thead>
            <tbody className="figure text-slate-700">
              {status.recent_runs.map((run) => (
                <tr key={run.id} className="border-t border-slate-100 align-top">
                  <td className="py-1.5">{formatDateTimeIST(run.started_at)}</td>
                  <td className="py-1.5">
                    {run.provider}
                    <span className="block text-slate-400">{run.trigger.toLowerCase()}</span>
                  </td>
                  <td className="py-1.5">
                    <RunStatus run={run} />
                    {run.error_code && (
                      <span className="block font-mono text-rose-700">{run.error_code}</span>
                    )}
                  </td>
                  <td className="py-1.5">
                    {run.rows_inserted} / {run.rows_updated} / {run.rows_rejected}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  )
}
