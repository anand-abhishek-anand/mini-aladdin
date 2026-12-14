import type { ReactNode } from 'react'

import { Card } from '../../components/Card'
import { Term } from '../../components/Term'
import type { MLGlobalExplanation, MLLocalExplanation, MLTaskKey } from '../../types/api'
import { formatDate } from '../../utils/format'
import { useForecastExplanation, useModelExplanation } from './useML'

// Validated palette: orange raises, blue lowers, around a neutral zero line. Every bar also
// carries its signed number, so colour is never the only cue.
const RAISES = 'var(--chart-orange)'
const LOWERS = 'var(--chart-blue)'

const PLAIN_FEATURES = new Set(['vol_ratio_5_63', 'rsi_14', 'beta_63d', 'volume_ratio_5_63'])

/** A feature in its own unit: most are returns or volatilities (percent), a few are not. */
export function formatFeature(name: string, value: number): string {
  if (name === 'rsi_14') return value.toFixed(0)
  if (PLAIN_FEATURES.has(name)) return value.toFixed(2)
  return `${(value * 100).toFixed(1)}%`
}

export function formatEffect(effect: number): string {
  const text = (Math.abs(effect) * 100).toFixed(1)
  if (text === '0.0') return '0.0%'
  return `${effect > 0 ? '+' : '−'}${text}%`
}

const pct = (v: number) => `${(v * 100).toFixed(1)}%`

/** "high" / "low" compared with every stock-day of the last year. */
function level(percentile: number): string {
  const p = Math.round(percentile * 100)
  if (p >= 80) return `high (above ${p}% of last year)`
  if (p <= 20) return `low (below ${100 - p}% of last year)`
  return `typical (above ${p}% of last year)`
}

function direction(value: number | null): string {
  if (value === null) return '—'
  if (value >= 0.5) return 'Higher raises it'
  if (value <= -0.5) return 'Higher lowers it'
  return 'Depends'
}

/** A bar growing left (lowers) or right (raises) from a shared zero line. */
function SignedBar({ shap, max }: { shap: number; max: number }) {
  const width = max > 0 ? (Math.abs(shap) / max) * 50 : 0
  return (
    <div aria-hidden className="relative h-3 min-w-24">
      <span className="absolute inset-y-[-4px] left-1/2 w-px bg-slate-300" />
      <span
        className={`absolute inset-y-0 ${shap >= 0 ? 'left-1/2 rounded-r' : 'right-1/2 rounded-l'}`}
        style={{ width: `${width}%`, background: shap >= 0 ? RAISES : LOWERS }}
      />
    </div>
  )
}

function MagnitudeBar({ value, max }: { value: number; max: number }) {
  return (
    <div aria-hidden className="h-3 min-w-20">
      <span
        className="block h-3 rounded-r"
        style={{ width: `${max > 0 ? (value / max) * 100 : 0}%`, background: LOWERS }}
      />
    </div>
  )
}

function Note({ children }: { children: ReactNode }) {
  return <p className="rounded-lg bg-slate-50 p-3 text-sm text-slate-700">{children}</p>
}

const HEAD = 'border-b border-slate-200 text-left text-xs text-slate-500 uppercase'

function LocalBody({ data }: { data: MLLocalExplanation }) {
  const max = Math.max(...data.groups.map((g) => Math.abs(g.shap)), 0)
  const maxFeature = Math.max(...data.features.map((f) => Math.abs(f.shap)), 0)
  return (
    <>
      <p className="text-sm text-slate-600">
        Starting from the model’s average, each family of inputs multiplies the{' '}
        {data.effect_on.replace('forecast ', '')} up or down. Together they give exactly the
        forecast.
      </p>
      <table className="mt-3 w-full text-sm">
        <caption className="sr-only">Effect of each family on the {data.symbol} forecast</caption>
        <thead className="sr-only">
          <tr>
            <th>Family</th>
            <th>Bar</th>
            <th>Effect</th>
          </tr>
        </thead>
        <tbody>
          <tr className="border-b border-slate-200">
            <td className="py-2 pr-3 text-slate-600" colSpan={2}>
              Model average
            </td>
            <td className="figure py-2 text-right font-mono text-slate-900">
              {pct(data.base_value)}
            </td>
          </tr>
          {data.groups.map((g) => (
            <tr key={g.key} className="border-b border-slate-100">
              <td className="py-2 pr-3 text-slate-800">{g.label}</td>
              <td className="w-1/3 py-2 pr-3">
                <SignedBar shap={g.shap} max={max} />
              </td>
              <td className="figure py-2 text-right font-mono text-slate-900">
                {formatEffect(g.effect)}
              </td>
            </tr>
          ))}
          <tr>
            <td className="py-2 pr-3 font-medium text-slate-900" colSpan={2}>
              Forecast for {data.symbol}
            </td>
            <td className="figure py-2 text-right font-mono font-semibold text-slate-900">
              {pct(data.prediction)}
            </td>
          </tr>
        </tbody>
      </table>
      <details className="mt-3">
        <summary className="cursor-pointer text-sm font-medium text-brand-700">
          All {data.features.length} inputs
        </summary>
        <div className="mt-2 max-h-96 overflow-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">
              Effect of each input on the {data.symbol} forecast
            </caption>
            <thead>
              <tr className={HEAD}>
                <th className="py-2 pr-3 font-medium">Input</th>
                <th className="py-2 pr-3 text-right font-medium">Value</th>
                <th className="py-2 pr-3 font-medium">
                  <span className="sr-only">Bar</span>
                </th>
                <th className="py-2 pr-3 text-right font-medium">Effect</th>
                <th className="py-2 text-right font-medium">SHAP</th>
              </tr>
            </thead>
            <tbody>
              {data.features.map((f) => (
                <tr key={f.name} className="border-b border-slate-100 align-top">
                  <td className="py-1.5 pr-3">
                    <span className="text-slate-800">{f.description}</span>
                    <span className="block text-xs text-slate-500">
                      {f.name}: {level(f.percentile)}
                    </span>
                  </td>
                  <td className="figure py-1.5 pr-3 text-right font-mono text-slate-600">
                    {formatFeature(f.name, f.value)}
                  </td>
                  <td className="w-1/5 py-2.5 pr-3">
                    <SignedBar shap={f.shap} max={maxFeature} />
                  </td>
                  <td className="figure py-1.5 pr-3 text-right font-mono text-slate-900">
                    {formatEffect(f.effect)}
                  </td>
                  <td className="figure py-1.5 text-right font-mono text-slate-500">
                    {f.shap.toFixed(4)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
      <p className="mt-3 text-xs text-slate-500">
        {data.model.name} v{data.model.version}, prices up to {formatDate(data.as_of)}.{' '}
        {data.notes.join(' ')}
      </p>
    </>
  )
}

/** Why the deployed model gave one stock its forecast. */
export function ForecastExplanation({ task, symbol }: { task: MLTaskKey; symbol: string }) {
  const query = useForecastExplanation(task, symbol)
  return (
    <Card title={`Why this forecast: ${symbol}`}>
      {query.isPending && <p className="text-sm text-slate-500">Loading…</p>}
      {query.isError && <Note>{query.error.message}</Note>}
      {query.data && <LocalBody data={query.data} />}
    </Card>
  )
}

function GlobalBody({ data }: { data: MLGlobalExplanation }) {
  const folds = data.permutation_folds ?? 0
  const maxGroup = Math.max(...data.groups.map((g) => g.mean_abs_shap), 0)
  const maxFeature = Math.max(...data.features.map((f) => f.mean_abs_shap), 0)
  const columns = (
    <>
      <th className="py-2 pr-3 font-medium" colSpan={2}>
        <Term definition="Average size of the SHAP effect over the last year, ignoring its sign: how much this input typically moves a forecast.">
          Used: typical effect
        </Term>
      </th>
      <th className="py-2 pr-3 text-right font-medium">
        <Term definition="Permutation importance: how much the error on unseen test quarters grows when this input is shuffled. Near zero or negative means the forecasts do not need it.">
          Helps: error added if shuffled
        </Term>
      </th>
      <th className="py-2 text-right font-medium">Quarters it helped</th>
    </>
  )
  const cells = (row: {
    mean_abs_shap: number
    typical_effect: number
    loss_increase: number
    folds_helped: number
    max: number
  }) => (
    <>
      <td className="w-1/5 py-2.5 pr-2">
        <MagnitudeBar value={row.mean_abs_shap} max={row.max} />
      </td>
      <td className="figure py-2 pr-3 text-right font-mono text-slate-900">
        ±{pct(row.typical_effect)}
      </td>
      <td className="figure py-2 pr-3 text-right font-mono text-slate-900">
        {row.loss_increase >= 0 ? '+' : '−'}
        {Math.abs(row.loss_increase).toFixed(4)}
      </td>
      <td className="figure py-2 text-right font-mono text-slate-900">
        {row.folds_helped} / {folds}
      </td>
    </>
  )
  return (
    <>
      {data.message && (
        <p role="status" className="mb-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
          {data.message}
        </p>
      )}
      <p className="text-sm text-slate-600">
        What the model <em>uses</em> is not always what <em>helps</em>. The bars show how much each
        family of inputs typically moves the {data.effect_on}; the last two columns show whether the
        forecasts on unseen quarters actually get worse without it.
      </p>
      <div className="relative mt-3 overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">Importance of each family of inputs</caption>
          <thead>
            <tr className={HEAD}>
              <th className="py-2 pr-3 font-medium">Family</th>
              {columns}
            </tr>
          </thead>
          <tbody>
            {data.groups.map((g) => (
              <tr key={g.key} className="border-b border-slate-100">
                <td className="py-2 pr-3 text-slate-800">{g.label}</td>
                {cells({ ...g, max: maxGroup })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <details className="mt-3">
        <summary className="cursor-pointer text-sm font-medium text-brand-700">
          All {data.features.length} inputs
        </summary>
        <div className="mt-2 max-h-[28rem] overflow-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">Importance of each input</caption>
            <thead>
              <tr className={HEAD}>
                <th className="py-2 pr-3 font-medium">Input</th>
                <th className="py-2 pr-3 font-medium">Direction</th>
                {columns}
              </tr>
            </thead>
            <tbody>
              {data.features.map((f) => (
                <tr key={f.name} className="border-b border-slate-100 align-top">
                  <td className="py-2 pr-3">
                    <span className="text-slate-800">{f.description}</span>
                    <span className="block text-xs text-slate-500">{f.name}</span>
                  </td>
                  <td className="py-2 pr-3 whitespace-nowrap text-slate-600">
                    {direction(f.direction)}
                  </td>
                  {cells({ ...f, max: maxFeature })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
      <p className="mt-3 text-xs text-slate-500">
        Typical effects from {data.rows?.toLocaleString('en-IN')} stock-days
        {data.start && data.end && ` (${formatDate(data.start)} – ${formatDate(data.end)})`}.{' '}
        {data.notes.join(' ')}
      </p>
    </>
  )
}

/** What a model relies on overall, and which of it improves unseen forecasts. */
export function ModelExplanation({ modelId }: { modelId: string }) {
  const query = useModelExplanation(modelId)
  return (
    <Card title="What the model relies on">
      {query.isPending && <p className="text-sm text-slate-500">Loading…</p>}
      {query.isError && <Note>{query.error.message}</Note>}
      {query.data &&
        (query.data.available ? (
          <GlobalBody data={query.data} />
        ) : (
          <Note>{query.data.message}</Note>
        ))}
    </Card>
  )
}
