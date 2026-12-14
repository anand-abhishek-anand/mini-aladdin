import { useIsFetching, useQueryClient } from '@tanstack/react-query'

import { Card, Field } from '../../components/Card'
import { StatusBadge } from '../../components/StatusBadge'
import { useLiveness, useReadiness } from './useSystemStatus'

function ErrorNotice({ message, requestId }: { message: string; requestId: string | null }) {
  return (
    <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">
      {message}
      {requestId && (
        <span className="mt-1 block font-mono text-xs text-rose-600">Request ID: {requestId}</span>
      )}
    </p>
  )
}

function Loading() {
  return (
    <p className="animate-pulse text-sm text-slate-500" aria-live="polite">
      Checking…
    </p>
  )
}

export function SystemStatusPage() {
  const queryClient = useQueryClient()
  const fetching = useIsFetching({ queryKey: ['health'] }) > 0
  const live = useLiveness()
  const ready = useReadiness()

  const apiTone = live.isPending ? 'pending' : live.isError ? 'down' : 'ok'
  const db = ready.data?.database
  const dbTone = ready.isPending ? 'pending' : db?.status === 'up' ? 'ok' : 'down'

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">System status</h1>
          <p className="mt-1 text-sm text-slate-500">
            Connectivity between the web app, the API and the database. Refreshes every 30 seconds.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void queryClient.invalidateQueries({ queryKey: ['health'] })}
          disabled={fetching}
          className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-on-ink shadow-sm transition hover:bg-slate-700 focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:outline-none disabled:opacity-60"
        >
          {fetching ? 'Refreshing…' : 'Refresh'}
        </button>
      </div>

      <div className="grid gap-6 md:grid-cols-2">
        <Card
          title="API"
          aside={
            <StatusBadge
              tone={apiTone}
              label={apiTone === 'ok' ? 'Live' : apiTone === 'down' ? 'Unreachable' : 'Checking'}
            />
          }
        >
          {live.isPending && <Loading />}
          {live.isError && (
            <ErrorNotice message={live.error.message} requestId={live.error.requestId} />
          )}
          {live.data && (
            <dl>
              <Field label="Service" value={live.data.app} />
              <Field label="Version" value={live.data.version} />
              <Field label="Environment" value={live.data.environment} />
            </dl>
          )}
        </Card>

        <Card
          title="Database"
          aside={
            <StatusBadge
              tone={dbTone}
              label={dbTone === 'ok' ? 'Ready' : dbTone === 'down' ? 'Not ready' : 'Checking'}
            />
          }
        >
          {ready.isPending && <Loading />}
          {ready.isError && (
            <ErrorNotice message={ready.error.message} requestId={ready.error.requestId} />
          )}
          {db && (
            <dl>
              <Field label="PostgreSQL" value={db.status === 'up' ? 'Connected' : 'Unavailable'} />
              <Field
                label="Query latency"
                value={db.latency_ms !== null ? `${db.latency_ms.toFixed(2)} ms` : '—'}
              />
              <Field label="Schema revision" value={db.migration_revision ?? '—'} />
              {db.error && <Field label="Error" value={db.error} />}
            </dl>
          )}
        </Card>
      </div>
    </div>
  )
}
