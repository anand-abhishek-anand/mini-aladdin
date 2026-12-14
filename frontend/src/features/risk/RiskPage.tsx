import { type FormEvent, useState } from 'react'
import { Link, useParams } from 'react-router'

import type { ApiError } from '../../api/client'
import { downloadRiskRun } from '../../api/risk'
import { LossDistributionChart } from '../../charts/RiskCharts'
import { Card } from '../../components/Card'
import { Segmented } from '../../components/Segmented'
import type {
  MethodResult,
  RiskDecomposition,
  RiskMethod,
  RiskReport,
  VaRRequest,
} from '../../types/api'
import { formatDate, formatDateTimeIST, formatINR, formatPercent } from '../../utils/format'
import { usePortfolio } from '../portfolio/usePortfolios'
import { StressPanel } from './StressPanel'
import { useLatestVar, useRiskRuns, useRunVar } from './useRisk'

const HORIZONS = [
  { key: '1', label: '1 day' },
  { key: '5', label: '5 days' },
  { key: '10', label: '10 days' },
  { key: '20', label: '20 days' },
] as const
const LOOKBACKS = [
  { key: '183', label: '6M' },
  { key: '365', label: '1Y' },
  { key: '730', label: '2Y' },
  { key: '1095', label: '3Y' },
] as const
const DISTRIBUTIONS = [
  { key: 'normal', label: 'Normal' },
  { key: 'student_t', label: 'Student-t (fat tails)' },
] as const
const CHART_METHODS = [
  { key: 'historical', label: 'Historical' },
  { key: 'monte_carlo', label: 'Monte Carlo' },
] as const

export const METHOD_LABELS: Record<RiskMethod, string> = {
  historical: 'Historical simulation',
  parametric: 'Parametric (normal)',
  monte_carlo: 'Monte Carlo',
}

export const levelLabel = (c: number) =>
  `${(c * 100).toFixed(Number.isInteger(Math.round(c * 1000) / 10) ? 0 : 1)}%`

const money = (value: string) => formatINR(Number(value))
const share = (value: number, digits = 1) => `${(value * 100).toFixed(digits)}%`

function RunForm({ pending, onRun }: { pending: boolean; onRun: (body: VaRRequest) => void }) {
  const [horizon, setHorizon] = useState<(typeof HORIZONS)[number]['key']>('1')
  const [lookback, setLookback] = useState<(typeof LOOKBACKS)[number]['key']>('365')
  const [distribution, setDistribution] = useState<'normal' | 'student_t'>('normal')
  const [simulations, setSimulations] = useState('10000')
  const [seed, setSeed] = useState('')

  function submit(event: FormEvent) {
    event.preventDefault()
    const parsedSeed = Number.parseInt(seed, 10)
    onRun({
      confidence_levels: [0.9, 0.95, 0.99],
      horizon_days: Number(horizon),
      lookback_days: Number(lookback),
      distribution,
      simulations: Number(simulations),
      seed: Number.isFinite(parsedSeed) ? parsedSeed : null,
    })
  }

  return (
    <form
      onSubmit={submit}
      aria-label="Risk settings"
      className="flex flex-wrap items-end gap-x-6 gap-y-3"
    >
      <div className="text-xs text-slate-600">
        <p className="mb-1">Horizon</p>
        <Segmented label="Horizon" options={HORIZONS} value={horizon} onChange={setHorizon} />
      </div>
      <div className="text-xs text-slate-600">
        <p className="mb-1">History used</p>
        <Segmented
          label="History used"
          options={LOOKBACKS}
          value={lookback}
          onChange={setLookback}
        />
      </div>
      <div className="text-xs text-slate-600">
        <p className="mb-1">Monte Carlo distribution</p>
        <Segmented
          label="Monte Carlo distribution"
          options={DISTRIBUTIONS}
          value={distribution}
          onChange={setDistribution}
        />
      </div>
      <label className="text-xs text-slate-600">
        Simulations
        <select
          value={simulations}
          onChange={(event) => setSimulations(event.target.value)}
          className="figure mt-1 block rounded-md border border-slate-300 bg-surface px-2 py-1"
        >
          <option value="10000">10,000</option>
          <option value="50000">50,000</option>
          <option value="100000">1,00,000</option>
        </select>
      </label>
      <label className="text-xs text-slate-600">
        Seed (optional)
        <input
          inputMode="numeric"
          pattern="[0-9]*"
          value={seed}
          placeholder="random"
          onChange={(event) => setSeed(event.target.value)}
          className="figure mt-1 block w-24 rounded-md border border-slate-300 px-2 py-1"
        />
      </label>
      <button
        type="submit"
        disabled={pending}
        className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-on-ink hover:bg-brand-700 focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:outline-none disabled:opacity-60"
      >
        {pending ? 'Running…' : 'Run VaR analysis'}
      </button>
      <p className="w-full text-xs text-slate-500">
        Confidence levels 90%, 95% and 99%. Each run is stored with its settings, data window and
        Monte Carlo seed, so it can be reproduced.
      </p>
    </form>
  )
}

function VaRTable({ report, level }: { report: RiskReport; level: number }) {
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-xs text-slate-500">
          <tr>
            <th scope="col" className="py-1 pr-3 font-medium">
              Model
            </th>
            {report.confidence_levels.map((c) => (
              <th
                key={c}
                scope="col"
                colSpan={2}
                className={`py-1 pr-3 text-right font-medium ${c === level ? 'text-slate-900' : ''}`}
              >
                {levelLabel(c)} VaR · CVaR
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="figure">
          {report.methods.map((method) => (
            <tr key={method.method} className="border-t border-slate-100 align-top">
              <th scope="row" className="py-2 pr-3 font-sans font-medium text-slate-800">
                {METHOD_LABELS[method.method]}
              </th>
              {method.estimates.flatMap((e) => [
                <td
                  key={`${e.confidence}-var`}
                  className={`py-2 pr-1 text-right ${e.confidence === level ? 'font-semibold text-slate-900' : 'text-slate-700'}`}
                >
                  {money(e.var_amount)}
                  <span className="block text-xs font-normal text-slate-500">
                    {share(e.var, 2)}
                  </span>
                </td>,
                <td
                  key={`${e.confidence}-cvar`}
                  className={`py-2 pr-3 text-right ${e.confidence === level ? 'text-slate-900' : 'text-slate-600'}`}
                >
                  {money(e.cvar_amount)}
                  <span className="block text-xs text-slate-500">{share(e.cvar, 2)}</span>
                </td>,
              ])}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-xs text-slate-500">
        Losses over{' '}
        {report.horizon_days === 1 ? '1 trading day' : `${report.horizon_days} trading days`}, in
        rupees and as a share of the total value ({money(report.total_value)}, cash included). CVaR
        is always at least VaR. Where the three models disagree, that spread is model risk.
      </p>
    </div>
  )
}

function MethodCard({ method }: { method: MethodResult }) {
  return (
    <article className="rounded-xl border border-slate-200 bg-surface p-4 text-sm shadow-sm">
      <h3 className="font-semibold text-slate-900">{METHOD_LABELS[method.method]}</h3>
      <p className="mt-0.5 text-xs text-slate-500">{method.model}</p>
      <h4 className="mt-3 text-xs font-medium tracking-wide text-slate-600 uppercase">
        Assumptions
      </h4>
      <ul className="mt-1 list-disc space-y-1 pl-4 text-xs text-slate-700">
        {method.assumptions.map((a) => (
          <li key={a}>{a}</li>
        ))}
      </ul>
      <h4 className="mt-3 text-xs font-medium tracking-wide text-amber-800 uppercase">
        Limitations
      </h4>
      <ul className="mt-1 list-disc space-y-1 pl-4 text-xs text-slate-700">
        {method.limitations.map((l) => (
          <li key={l}>{l}</li>
        ))}
      </ul>
    </article>
  )
}

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-surface p-4 shadow-sm">
      <p className="text-xs text-slate-500">{label}</p>
      <p className="figure mt-1 text-lg font-semibold text-slate-900">{value}</p>
      {note && <p className="mt-0.5 text-xs text-slate-400">{note}</p>}
    </div>
  )
}

function DecompositionCard({ d, horizon }: { d: RiskDecomposition; horizon: number }) {
  const benefit = Number(d.undiversified_var_amount) - Number(d.diversified_var_amount)
  return (
    <Card title={`Where the risk comes from (${levelLabel(d.confidence)}, ${horizon}-day)`}>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Tile label="Portfolio volatility" value={share(d.volatility)} note="annualised" />
        <Tile
          label="Diversification ratio"
          value={d.diversification_ratio.toFixed(2)}
          note="1.00 = no diversification benefit"
        />
        <Tile
          label="Diversification saves"
          value={formatINR(benefit)}
          note={`VaR if every pair moved together: ${money(d.undiversified_var_amount)}`}
        />
        <Tile
          label="Average correlation"
          value={d.average_correlation === null ? '—' : d.average_correlation.toFixed(2)}
          note="between pairs of holdings"
        />
      </div>

      <div className="relative mt-5 overflow-x-auto">
        <table className="w-full text-left text-sm">
          <caption className="mb-2 text-left text-xs text-slate-500">
            Risk share uses Euler&apos;s rule: the holdings&apos; shares add up to 100% of the
            portfolio&apos;s volatility. A share well above the weight means a holding adds more
            risk than its size suggests.
          </caption>
          <thead className="text-xs text-slate-500">
            <tr>
              {[
                'Holding',
                'Weight vs risk share',
                'Volatility',
                'Beta',
                'Component VaR',
                'Standalone VaR',
              ].map((h, i) => (
                <th
                  key={h}
                  scope="col"
                  className={`py-1 pr-3 font-medium ${i > 1 ? 'text-right' : ''}`}
                >
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="figure">
            {d.assets.map((a) => (
              <tr key={a.symbol} className="border-t border-slate-100">
                <th scope="row" className="py-1.5 pr-3 font-normal">
                  <span className="font-mono text-xs text-slate-900">{a.symbol}</span>
                  <span className="block font-sans text-xs text-slate-500">
                    {a.sector ?? 'Unclassified'}
                  </span>
                </th>
                <td className="w-56 py-1.5 pr-3">
                  <div className="space-y-1 text-xs">
                    <div className="flex items-center gap-2">
                      <span className="w-10 text-right text-slate-600">{share(a.weight)}</span>
                      <div className="h-1.5 flex-1 rounded-full bg-slate-100" aria-hidden>
                        <div
                          className="h-1.5 rounded-full bg-(--chart-context)"
                          style={{
                            width: `${Math.min(1, Math.max(0, a.weight)) * 100}%`,
                          }}
                        />
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="w-10 text-right font-medium text-slate-900">
                        {share(a.risk_share)}
                      </span>
                      <div className="h-1.5 flex-1 rounded-full bg-slate-100" aria-hidden>
                        <div
                          className="h-1.5 rounded-full bg-(--chart-blue)"
                          style={{
                            width: `${Math.min(1, Math.max(0, a.risk_share)) * 100}%`,
                          }}
                        />
                      </div>
                    </div>
                  </div>
                </td>
                <td className="py-1.5 pr-3 text-right">{share(a.volatility)}</td>
                <td className="py-1.5 pr-3 text-right">
                  {a.beta === null ? '—' : a.beta.toFixed(2)}
                </td>
                <td className="py-1.5 pr-3 text-right">{money(a.component_var_amount)}</td>
                <td className="py-1.5 pr-3 text-right text-slate-600">
                  {money(a.standalone_var_amount)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <ul className="mt-2 flex gap-4 text-xs text-slate-600" aria-label="Legend">
          <li className="flex items-center gap-1.5">
            <span aria-hidden className="h-1.5 w-3 rounded-full bg-(--chart-context)" /> Weight
            (share of total value)
          </li>
          <li className="flex items-center gap-1.5">
            <span aria-hidden className="h-1.5 w-3 rounded-full bg-(--chart-blue)" /> Risk share
          </li>
        </ul>
        <p className="mt-1 text-xs text-slate-500">
          Component VaRs add up to the parametric VaR ({money(d.diversified_var_amount)}).
          Standalone VaR is each position&apos;s VaR on its own; their sum exceeds the total because
          holdings partly offset each other.
        </p>
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <div>
          <h3 className="mb-2 text-sm font-medium text-slate-700">Concentration</h3>
          <dl className="grid grid-cols-2 gap-2 text-xs">
            <div>
              <dt className="text-slate-500">Effective number of holdings</dt>
              <dd className="figure text-slate-900">
                {d.concentration.effective_holdings.toFixed(1)}
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">Largest holding</dt>
              <dd className="figure text-slate-900">{share(d.concentration.top_holding_weight)}</dd>
            </div>
            <div>
              <dt className="text-slate-500">Top five holdings</dt>
              <dd className="figure text-slate-900">{share(d.concentration.top_five_weight)}</dd>
            </div>
            <div>
              <dt className="text-slate-500">Herfindahl index (HHI)</dt>
              <dd className="figure text-slate-900">{d.concentration.hhi.toFixed(3)}</dd>
            </div>
          </dl>
          <h4 className="mt-3 mb-1 text-xs text-slate-500">Sector weights (invested part)</h4>
          <ul className="space-y-1.5">
            {Object.entries(d.concentration.sector_weights).map(([sector, weight]) => (
              <li key={sector} className="text-xs">
                <div className="flex justify-between gap-2 text-slate-700">
                  <span className="truncate">{sector}</span>
                  <span className="figure text-slate-900">{share(weight)}</span>
                </div>
                <div className="mt-0.5 h-1.5 rounded-full bg-slate-100" aria-hidden>
                  <div
                    className="h-1.5 rounded-full bg-(--chart-blue)"
                    style={{ width: `${weight * 100}%` }}
                  />
                </div>
              </li>
            ))}
          </ul>
          {d.concentration.flags.length > 0 && (
            <ul className="mt-3 space-y-1 text-xs text-amber-900">
              {d.concentration.flags.map((f) => (
                <li key={f}>
                  <span aria-hidden>⚠ </span>
                  {f}
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <h3 className="mb-2 text-sm font-medium text-slate-700">Downside</h3>
          <dl className="grid grid-cols-2 gap-2 text-xs">
            <div>
              <dt className="text-slate-500">Downside semi-deviation</dt>
              <dd className="figure text-slate-900">{share(d.downside.semi_deviation)} p.a.</dd>
            </div>
            <div>
              <dt className="text-slate-500">Share of down days</dt>
              <dd className="figure text-slate-900">{share(d.downside.share_of_down_days, 0)}</dd>
            </div>
            <div>
              <dt className="text-slate-500">Worst day (today&apos;s weights)</dt>
              <dd className="figure text-rose-700">
                {formatPercent(d.downside.worst_day)}{' '}
                <span className="text-slate-500">on {formatDate(d.downside.worst_day_date)}</span>
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">Worst {horizon}-day stretch</dt>
              <dd className="figure text-rose-700">
                {formatPercent(d.downside.worst_window)}{' '}
                <span className="text-slate-500">to {formatDate(d.downside.worst_window_end)}</span>
              </dd>
            </div>
          </dl>
          <ul className="mt-3 list-disc space-y-1 pl-4 text-xs text-slate-600">
            {[...d.assumptions, ...d.limitations].map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </div>
      </div>
    </Card>
  )
}

function RunHistory({ portfolioId }: { portfolioId: string }) {
  const runs = useRiskRuns(portfolioId)
  const [failed, setFailed] = useState<string | null>(null)
  async function download(id: string, format: 'csv' | 'json') {
    setFailed(null)
    try {
      await downloadRiskRun(portfolioId, id, format)
    } catch (error) {
      setFailed((error as ApiError).message)
    }
  }
  return (
    <Card title="Stored runs">
      {runs.isPending && <p className="text-sm text-slate-500">Loading…</p>}
      {runs.isError && <p className="text-sm text-slate-600">{runs.error.message}</p>}
      {runs.data?.length === 0 && <p className="text-sm text-slate-500">No runs yet.</p>}
      {failed && (
        <p role="alert" className="mb-2 text-sm text-rose-700">
          {failed}
        </p>
      )}
      <ul className="divide-y divide-slate-100 text-sm">
        {runs.data?.map((run) => (
          <li key={run.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <div>
              <p className="text-slate-900">
                <span className="mr-2 rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">
                  {run.analysis_type === 'STRESS_TEST' ? 'Stress test' : 'VaR'}
                </span>
                {run.headline}
              </p>
              <p className="text-xs text-slate-500">
                {formatDateTimeIST(run.created_at)}
                {run.data_start && run.data_end && (
                  <>
                    {' '}
                    · data {formatDate(run.data_start)} – {formatDate(run.data_end)}
                  </>
                )}
              </p>
            </div>
            <div className="flex gap-2 text-xs">
              {(['csv', 'json'] as const).map((format) => (
                <button
                  key={format}
                  type="button"
                  onClick={() => void download(run.id, format)}
                  className="rounded-md border border-slate-300 bg-surface px-2 py-1 font-medium text-slate-700 hover:bg-slate-50"
                >
                  {format.toUpperCase()}
                </button>
              ))}
            </div>
          </li>
        ))}
      </ul>
    </Card>
  )
}

function ErrorPanel({ error }: { error: ApiError }) {
  const needsPrices = ['INSUFFICIENT_HISTORY', 'NO_PRICE_HISTORY', 'NO_DATA_IN_WINDOW'].includes(
    error.code,
  )
  return (
    <div
      role="alert"
      className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900"
    >
      <p>{error.message}</p>
      {needsPrices && (
        <Link to="/market" className="mt-2 inline-block font-medium text-brand-700 hover:underline">
          Go to Market data to sync prices
        </Link>
      )}
    </div>
  )
}

export function RiskPage() {
  const { portfolioId = '' } = useParams()
  const portfolio = usePortfolio(portfolioId)
  const latest = useLatestVar(portfolioId)
  const run = useRunVar(portfolioId)
  const [level, setLevel] = useState(0.95)
  const [chartMethod, setChartMethod] = useState<'historical' | 'monte_carlo'>('historical')
  const report = latest.data

  if (portfolio.isError) {
    return (
      <p role="alert" className="py-12 text-center text-slate-700">
        {portfolio.error.message}
      </p>
    )
  }

  const levels = report?.confidence_levels ?? []
  const shownLevel = levels.includes(level) ? level : (levels[levels.length - 1] ?? 0.95)
  const chartSource = report?.methods.find((m) => m.method === chartMethod)
  const chartEstimate = chartSource?.estimates.find((e) => e.confidence === shownLevel)
  const historical = report?.methods
    .find((m) => m.method === 'historical')
    ?.estimates.find((e) => e.confidence === shownLevel)

  return (
    <div className="space-y-6">
      <header>
        <Link to={`/portfolios/${portfolioId}`} className="text-xs text-slate-500 hover:underline">
          ← {portfolio.data?.name ?? 'Portfolio'}
        </Link>
        <h1 className="mt-1 text-2xl font-semibold text-slate-900">Risk</h1>
        {report && (
          <p className="mt-1 text-sm text-slate-500">
            Holdings as of {formatDate(report.as_of)} · total value {money(report.total_value)}{' '}
            (cash {money(report.cash)}) · {report.observations} daily returns,{' '}
            {formatDate(report.data_start)} – {formatDate(report.data_end)} · prices:{' '}
            {report.price_source} · run {formatDateTimeIST(report.created_at)}
          </p>
        )}
      </header>

      <Card title="Value at Risk settings">
        <RunForm pending={run.isPending} onRun={(body) => run.mutate(body)} />
      </Card>

      {run.isError && <ErrorPanel error={run.error} />}
      {latest.isPending && (
        <p className="animate-pulse text-sm text-slate-500">Loading the last run…</p>
      )}
      {latest.isError && <ErrorPanel error={latest.error} />}
      {latest.data === null && !run.isPending && (
        <div className="rounded-xl border border-dashed border-slate-300 bg-surface p-8 text-center text-sm text-slate-600">
          No risk analysis yet. Choose the settings above and run one.
        </div>
      )}

      {report && (
        <>
          {report.warnings.length > 0 && (
            <ul
              role="note"
              className="space-y-1 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900"
            >
              {report.warnings.map((w) => (
                <li key={w}>
                  <span aria-hidden>⚠ </span>
                  {w}
                </li>
              ))}
            </ul>
          )}

          {historical && (
            <p className="rounded-xl border border-slate-200 bg-surface p-4 text-sm text-slate-800 shadow-sm">
              {historical.statement}
            </p>
          )}

          <Card
            title="VaR and CVaR by model"
            aside={
              <Segmented
                label="Highlighted confidence"
                options={levels.map((c) => ({
                  key: String(c),
                  label: levelLabel(c),
                }))}
                value={String(shownLevel)}
                onChange={(v) => setLevel(Number(v))}
              />
            }
          >
            <VaRTable report={report} level={shownLevel} />
          </Card>

          {chartSource && chartEstimate && (
            <Card
              title="Distribution of outcomes"
              aside={
                <Segmented
                  label="Outcomes from"
                  options={CHART_METHODS}
                  value={chartMethod}
                  onChange={setChartMethod}
                />
              }
            >
              <LossDistributionChart
                bins={chartSource.distribution}
                varLoss={chartEstimate.var}
                cvarLoss={chartEstimate.cvar}
                confidence={shownLevel}
                totalValue={Number(report.total_value)}
                horizonDays={report.horizon_days}
              />
              {chartSource.worst_loss_in_sample !== null && (
                <p className="mt-1 text-xs text-slate-600">
                  Worst outcome in this sample: a loss of{' '}
                  <span className="figure">
                    {share(chartSource.worst_loss_in_sample, 2)} (
                    {formatINR(chartSource.worst_loss_in_sample * Number(report.total_value))})
                  </span>
                  , {(chartSource.worst_loss_in_sample / chartEstimate.var).toFixed(1)}× the VaR. It
                  is the worst seen here, not the worst possible.
                </p>
              )}
            </Card>
          )}

          <section aria-label="Models" className="grid gap-4 lg:grid-cols-3">
            {report.methods.map((m) => (
              <MethodCard key={m.method} method={m} />
            ))}
          </section>

          <DecompositionCard d={report.decomposition} horizon={report.horizon_days} />
        </>
      )}

      <StressPanel portfolioId={portfolioId} />
      <RunHistory portfolioId={portfolioId} />

      {report && (
        <Card title="Reading these numbers">
          <ul className="list-disc space-y-1 pl-5 text-xs text-slate-600">
            {report.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
          <p className="mt-3 text-xs text-slate-500">
            Risk estimates describe the past window, not the future. Educational tool, not
            investment advice.
          </p>
        </Card>
      )}
    </div>
  )
}
