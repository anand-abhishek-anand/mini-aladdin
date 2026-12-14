import { useMemo, useRef, useState } from 'react'
import { Link } from 'react-router'

import type { ApiError } from '../../api/client'
import { useSession } from '../../auth/session'
import { FoldScoresChart } from '../../charts/MLCharts'
import { Card, Field } from '../../components/Card'
import { Segmented } from '../../components/Segmented'
import { StatusBadge } from '../../components/StatusBadge'
import { Term } from '../../components/Term'
import type {
  MLModelDetail,
  MLModelSummary,
  MLTaskKey,
  MLTaskPredictions,
  MLPredictionRow,
} from '../../types/api'
import { formatDate, formatDateTimeIST } from '../../utils/format'
import { ForecastExplanation, ModelExplanation } from './Explanations'
import { useJob, useMLModel, useMLModels, usePredictions, useTrainModels } from './useML'

const TASKS: readonly { key: MLTaskKey; label: string }[] = [
  { key: 'volatility', label: 'Volatility (20 days)' },
  { key: 'outperform', label: 'Beat NIFTY 50 (5 days)' },
]

export const METRIC_LABELS: Record<string, string> = {
  log_loss: 'Log loss',
  brier: 'Brier score',
  auc: 'AUC',
  accuracy: 'Accuracy',
  share_positive: 'Share that beat NIFTY',
  rmse_log_vol: 'RMSE of log volatility',
  mae_vol: 'Mean abs. error (vol points)',
  bias_log_vol: 'Bias (log vol)',
  r2_log_vol: 'R² (log vol)',
}

const METRIC_HELP: Record<string, string> = {
  log_loss:
    'Penalises confident wrong probabilities heavily. A coin flip (always 50%) scores ln 2 ≈ 0.693; lower is better.',
  rmse_log_vol:
    'Typical size of the forecast error in log volatility; 0.30 means forecasts are typically off by about 30%. Lower is better.',
  auc: 'Chance that a random stock that did beat NIFTY got a higher probability than one that did not. 0.5 = no skill.',
}

const pct = (v: number, digits = 1) => `${(v * 100).toFixed(digits)}%`
const num = (v: number | null | undefined, digits = 4) =>
  v === null || v === undefined || Number.isNaN(v) ? '—' : v.toFixed(digits)

function statusTone(status: string): 'ok' | 'down' | 'pending' {
  if (status === 'DEPLOYED') return 'ok'
  if (status === 'RETIRED') return 'down'
  return 'pending'
}

function TrainPanel() {
  const train = useTrainModels()
  const [taskId, setTaskId] = useState<string | null>(null)
  const job = useJob(taskId)
  const state = job.data?.state
  const running = Boolean(taskId) && state !== 'SUCCESS' && state !== 'FAILURE'
  const models = (job.data?.result?.models ?? []) as {
    name: string
    version: number
    status: string
    beats_baseline: boolean
  }[]
  return (
    <Card title="Train models (admin)">
      <p className="text-sm text-slate-600">
        Retrains both models on all stored prices, validates them walk-forward, logs everything to
        MLflow and deploys a model only if it beats its naive baseline. Takes a few minutes in the
        background worker.
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button
          type="button"
          disabled={running || train.isPending}
          onClick={() =>
            train.mutate(['volatility', 'outperform'], {
              onSuccess: (accepted) => setTaskId(accepted.task_id),
            })
          }
          className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-on-ink shadow-sm hover:bg-brand-700 disabled:opacity-50"
        >
          {running ? 'Training…' : 'Train and validate'}
        </button>
        {taskId && (
          <span role="status" className="text-sm text-slate-600">
            Job {state ?? 'QUEUED'}
          </span>
        )}
      </div>
      {train.isError && (
        <p role="alert" className="mt-3 text-sm text-rose-700">
          {train.error.message}
        </p>
      )}
      {state === 'FAILURE' && (
        <p role="alert" className="mt-3 text-sm text-rose-700">
          Training failed ({String(job.data?.result?.error ?? 'error')}). See the worker log.
        </p>
      )}
      {state === 'SUCCESS' && (
        <ul className="mt-3 space-y-1 text-sm text-slate-700">
          {models.map((m) => (
            <li key={m.name}>
              {m.name} v{m.version}: {m.status}{' '}
              {m.beats_baseline ? '(beat its baseline)' : '(did not beat its baseline)'}
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

function ModelSummary({ model, detail }: { model: MLModelSummary; detail?: MLModelDetail }) {
  const metric = METRIC_LABELS[model.primary_metric] ?? model.primary_metric
  return (
    <dl>
      <Field
        label="Status"
        value={<StatusBadge tone={statusTone(model.status)} label={model.status} />}
      />
      <Field label="Model" value={`${model.name} v${model.version} · ${model.algorithm}`} />
      <Field
        label="Trained on"
        value={
          model.train_start && model.train_end
            ? `${formatDate(model.train_start)} – ${formatDate(model.train_end)}`
            : '—'
        }
      />
      <Field label="Stocks" value={model.stocks ?? '—'} />
      <Field
        label={
          <Term definition={METRIC_HELP[model.primary_metric] ?? metric}>
            {metric}, out of sample
          </Term>
        }
        value={`${num(model.model_score)} vs ${num(model.baseline_score)} (${model.baseline ?? 'baseline'})`}
      />
      {detail && (
        <Field
          label="Validation"
          value={`${detail.folds.length} walk-forward folds, ${String(detail.validation.purge_days ?? '')}-day purge`}
        />
      )}
      <Field label="Trained at" value={formatDateTimeIST(model.created_at)} />
      {model.mlflow_run_id && (
        <Field
          label="MLflow run"
          value={<span title={model.model_uri ?? ''}>{model.mlflow_run_id.slice(0, 12)}…</span>}
        />
      )}
    </dl>
  )
}

function ValidationTable({ detail }: { detail: MLModelDetail }) {
  // Primary metric first (JSONB does not keep key order).
  const primary = detail.primary_metric
  const keys = [
    primary,
    ...Object.keys(detail.candidates[0]?.mean ?? {}).filter((k) => k !== primary),
  ]
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full text-sm">
        <caption className="sr-only">Walk-forward scores of every candidate</caption>
        <thead>
          <tr className="border-b border-slate-200 text-left text-xs text-slate-500 uppercase">
            <th className="py-2 pr-3 font-medium">Candidate</th>
            {keys.map((k) => (
              <th key={k} className="py-2 pr-3 text-right font-medium">
                {METRIC_LABELS[k] ?? k}
              </th>
            ))}
            <th className="py-2 pr-3 text-right font-medium">Folds beating baseline</th>
            <th className="py-2 text-right font-medium">Deploy rule</th>
          </tr>
        </thead>
        <tbody>
          {detail.candidates.map((c) => (
            <tr
              key={c.name}
              className={`border-b border-slate-100 ${c.chosen ? 'bg-brand-50/60' : ''}`}
            >
              <td className="py-2 pr-3 text-slate-800">
                {c.label}
                {c.baseline && <span className="ml-2 text-xs text-slate-500">baseline</span>}
                {c.chosen && (
                  <span className="ml-2 text-xs font-medium text-brand-700">best model</span>
                )}
              </td>
              {keys.map((k) => (
                <td key={k} className="figure py-2 pr-3 text-right font-mono text-slate-900">
                  {num(c.mean[k])}
                </td>
              ))}
              <td className="figure py-2 pr-3 text-right font-mono text-slate-900">
                {c.folds_beating_baseline === null
                  ? '—'
                  : `${c.folds_beating_baseline} / ${detail.folds.length}`}
              </td>
              <td className="py-2 text-right text-xs">
                {c.passes_deploy_rule === true && (
                  <span className="font-medium text-emerald-700">Passes</span>
                )}
                {c.passes_deploy_rule === false && <span className="text-slate-500">Fails</span>}
                {(c.passes_deploy_rule === null || c.passes_deploy_rule === undefined) && '—'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {detail.deploy_rule && (
        <p className="mt-2 text-xs text-slate-500">Deploy rule: {detail.deploy_rule}</p>
      )}
    </div>
  )
}

function PredictionTable({
  data,
  filter,
  selected,
  onExplain,
}: {
  data: MLTaskPredictions
  filter: string
  selected: string | undefined
  onExplain: (symbol: string) => void
}) {
  const rows = useMemo(() => {
    const q = filter.trim().toUpperCase()
    const matching = q
      ? data.rows.filter(
          (r) => r.symbol.toUpperCase().includes(q) || r.name.toUpperCase().includes(q),
        )
      : data.rows
    return [...matching].sort((a, b) => b.prediction - a.prediction)
  }, [data.rows, filter])
  const vol = data.task === 'volatility'
  const current = (r: MLPredictionRow) => Number(r.details.current_vol_21d)
  return (
    <div className="max-h-[32rem] overflow-y-auto">
      <table className="w-full text-sm">
        <caption className="sr-only">{data.label}</caption>
        <thead className="sticky top-0 bg-surface">
          <tr className="border-b border-slate-200 text-left text-xs text-slate-500 uppercase">
            <th className="py-2 pr-3 font-medium">Stock</th>
            <th className="py-2 pr-3 font-medium">Sector</th>
            <th className="py-2 pr-3 text-right font-medium">
              {vol ? 'Forecast vol (20d)' : 'P(beat NIFTY)'}
            </th>
            {vol && <th className="py-2 pr-3 text-right font-medium">Last month's vol</th>}
            {vol && <th className="py-2 pr-3 text-right font-medium">Change</th>}
            <th className="py-2 font-medium">
              <span className="sr-only">Explain</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr
              key={r.symbol}
              className={`border-b border-slate-100 ${r.symbol === selected ? 'bg-brand-50/60' : ''}`}
            >
              <td className="py-1.5 pr-3">
                <Link
                  to={`/market/${encodeURIComponent(r.symbol)}`}
                  className="font-medium text-slate-900 hover:text-brand-700"
                >
                  {r.symbol}
                </Link>
                <span className="ml-2 text-xs text-slate-500">{r.name}</span>
              </td>
              <td className="py-1.5 pr-3 text-slate-600">{r.sector ?? '—'}</td>
              <td className="figure py-1.5 pr-3 text-right font-mono text-slate-900">
                {pct(r.prediction)}
              </td>
              {vol && (
                <td className="figure py-1.5 pr-3 text-right font-mono text-slate-600">
                  {pct(current(r))}
                </td>
              )}
              {vol && (
                <td className="figure py-1.5 pr-3 text-right font-mono text-slate-600">
                  {`${r.prediction >= current(r) ? '+' : ''}${((r.prediction / current(r) - 1) * 100).toFixed(0)}%`}
                </td>
              )}
              <td className="py-1.5 text-right">
                <button
                  type="button"
                  aria-label={`Explain ${r.symbol}`}
                  aria-pressed={r.symbol === selected}
                  onClick={() => onExplain(r.symbol)}
                  className="rounded px-2 py-0.5 text-xs font-medium text-brand-700 hover:bg-brand-50"
                >
                  Why?
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 && (
        <p className="py-6 text-center text-sm text-slate-500">No stock matches “{filter}”.</p>
      )}
    </div>
  )
}

/** Stocks in the universe with no forecast, and why: never dropped without a word. */
function MissingForecasts({ missing }: { missing: Record<string, string> }) {
  const entries = Object.entries(missing)
  if (entries.length === 0) return null
  return (
    <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
      <p className="font-medium">
        No forecast for {entries.length} {entries.length === 1 ? 'stock' : 'stocks'}:
      </p>
      <ul className="mt-1 space-y-0.5">
        {entries.map(([symbol, reason]) => (
          <li key={symbol}>
            <Link
              to={`/market/${encodeURIComponent(symbol)}`}
              className="font-medium hover:underline"
            >
              {symbol}
            </Link>
            : {reason}
          </li>
        ))}
      </ul>
    </div>
  )
}

function TaskView({ task }: { task: MLTaskKey }) {
  const predictions = usePredictions(task)
  const data = predictions.data
  const detail = useMLModel(data?.model?.id)
  const history = useMLModels(task)
  const [filter, setFilter] = useState('')
  const [picked, setPicked] = useState<string | null>(null)
  const explanation = useRef<HTMLDivElement>(null)

  if (predictions.isPending) return <p className="text-sm text-slate-500">Loading…</p>
  if (predictions.isError) return <ErrorPanel error={predictions.error} />
  if (!data) return null
  // Until the user picks a stock, explain the highest forecast (the first row of the table).
  const highest = data.rows.reduce<MLPredictionRow | undefined>(
    (best, r) => (best && best.prediction >= r.prediction ? best : r),
    undefined,
  )
  const selected = data.rows.some((r) => r.symbol === picked)
    ? (picked ?? undefined)
    : highest?.symbol
  const explain = (symbol: string) => {
    setPicked(symbol)
    // On narrow screens the explanation sits below the table: bring it into view.
    explanation.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' })
  }
  const metricLabel = METRIC_LABELS[data.model?.primary_metric ?? ''] ?? 'Score'

  return (
    <div className="space-y-6">
      {data.model?.synthetic && (
        <p role="alert" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
          Trained on synthetic demo prices: illustrative only.
        </p>
      )}
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Model">
          {data.model ? (
            <ModelSummary model={data.model} detail={detail.data} />
          ) : (
            <p className="text-sm text-slate-600">{data.message}</p>
          )}
        </Card>
        <div className="lg:col-span-2">
          <Card title="Walk-forward validation">
            {detail.data ? (
              <>
                <p className="mb-2 text-xs text-slate-500">
                  Out-of-sample error in each test quarter. Lower is better; dashed lines are the
                  naive baselines.
                </p>
                <FoldScoresChart
                  candidates={detail.data.candidates}
                  folds={detail.data.folds}
                  metricLabel={metricLabel}
                />
                <ValidationTable detail={detail.data} />
              </>
            ) : (
              <p className="text-sm text-slate-500">
                {data.model ? 'Loading…' : 'Train a model to see its validation.'}
              </p>
            )}
          </Card>
        </div>
      </div>

      <Card
        title={data.label}
        aside={
          data.deployed && (
            <input
              type="search"
              aria-label="Filter stocks"
              placeholder="Filter stocks"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
            />
          )
        }
      >
        {data.deployed ? (
          <>
            <p className="mb-3 text-sm text-slate-600">
              Made from prices up to the close of {data.as_of ? formatDate(data.as_of) : '—'}. A
              forecast, not advice: the validation above shows how far off such forecasts have been.
            </p>
            {data.message && (
              <p role="status" className="mb-3 rounded-lg bg-amber-50 p-2 text-sm text-amber-900">
                {data.message}
              </p>
            )}
            <PredictionTable data={data} filter={filter} selected={selected} onExplain={explain} />
            <MissingForecasts missing={data.missing} />
          </>
        ) : (
          <p role="status" className="rounded-lg bg-slate-50 p-4 text-sm text-slate-700">
            {data.message}
          </p>
        )}
      </Card>

      {data.deployed && selected && (
        <div ref={explanation}>
          <ForecastExplanation task={task} symbol={selected} />
        </div>
      )}
      {data.model && <ModelExplanation modelId={data.model.id} />}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Assumptions and limitations">
          <ul className="list-disc space-y-1 pl-5 text-sm text-slate-700">
            {[...data.assumptions, ...data.limitations].map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          {detail.data && Object.keys(detail.data.data.excluded ?? {}).length > 0 && (
            <p className="mt-3 text-xs text-slate-500">
              Excluded: {Object.keys(detail.data.data.excluded ?? {}).join(', ')} (same companies as
              their NSE listings).
            </p>
          )}
        </Card>
        <Card title="Version history">
          <ul className="divide-y divide-slate-100 text-sm">
            {(history.data ?? []).map((m) => (
              <li key={m.id} className="flex items-center justify-between gap-3 py-2">
                <span className="text-slate-800">
                  v{m.version} · {m.algorithm}
                  <span className="ml-2 text-xs text-slate-500">
                    {formatDateTimeIST(m.created_at)}
                  </span>
                </span>
                <span className="flex items-center gap-2">
                  <span className="figure font-mono text-xs text-slate-600">
                    {num(m.model_score)} vs {num(m.baseline_score)}
                  </span>
                  <StatusBadge tone={statusTone(m.status)} label={m.status} />
                </span>
              </li>
            ))}
          </ul>
          {history.data?.length === 0 && <p className="text-sm text-slate-500">No versions yet.</p>}
        </Card>
      </div>
    </div>
  )
}

function ErrorPanel({ error }: { error: ApiError }) {
  return (
    <div
      role="alert"
      className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900"
    >
      {error.message}
    </div>
  )
}

export function PredictionsPage() {
  const sessionState = useSession()
  const isAdmin = sessionState.status === 'signed_in' && sessionState.user.role === 'ADMIN'
  const [task, setTask] = useState<MLTaskKey>('volatility')
  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Predictions</h1>
          <p className="mt-1 max-w-3xl text-sm text-slate-600">
            Machine-learning forecasts for every stock, validated on data the models never saw. A
            model is only deployed if it beats a naive rule; when none does, no forecast is shown.
          </p>
        </div>
        <Segmented label="Prediction task" options={TASKS} value={task} onChange={setTask} />
      </header>
      {isAdmin && <TrainPanel />}
      <TaskView key={task} task={task} />
    </div>
  )
}
