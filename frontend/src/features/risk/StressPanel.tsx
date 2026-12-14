import { type FormEvent, useState } from 'react'

import { Card } from '../../components/Card'
import type { CustomScenarioInput, Scenario, StressReport, StressResult } from '../../types/api'
import { formatINR, formatPercent } from '../../utils/format'
import { useRunStress, useScenarios } from './useRisk'

interface ShockRow {
  id: number
  target: string
  percent: string
}

const KIND_LABEL: Record<Scenario['kind'], string> = {
  price: 'Price shock',
  historical: 'Historical replay',
  risk_model: 'Risk model',
}

const money = (value: string) => formatINR(Number(value))
const tone = (value: number) =>
  value < 0 ? 'text-rose-700' : value > 0 ? 'text-emerald-700' : 'text-slate-900'

/** "-15" -> -0.15; blank or invalid -> null. */
function toShock(percent: string): number | null {
  if (percent.trim() === '') return null
  const value = Number(percent)
  return Number.isFinite(value) ? value / 100 : null
}

function ShockRows({
  label,
  options,
  rows,
  onChange,
}: {
  label: string
  options: string[]
  rows: ShockRow[]
  onChange: (rows: ShockRow[]) => void
}) {
  const update = (id: number, patch: Partial<ShockRow>) =>
    onChange(rows.map((row) => (row.id === id ? { ...row, ...patch } : row)))
  return (
    <fieldset className="text-xs text-slate-600">
      <legend className="mb-1">{label}</legend>
      {rows.map((row) => (
        <div key={row.id} className="mb-1 flex items-center gap-2">
          <select
            aria-label={`${label}: target`}
            value={row.target}
            onChange={(event) => update(row.id, { target: event.target.value })}
            className="rounded-md border border-slate-300 bg-surface px-2 py-1"
          >
            {options.map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
          <input
            aria-label={`${label}: shock in percent`}
            inputMode="decimal"
            value={row.percent}
            onChange={(event) => update(row.id, { percent: event.target.value })}
            className="figure w-20 rounded-md border border-slate-300 px-2 py-1"
            placeholder="-10"
          />
          <span>%</span>
          <button
            type="button"
            onClick={() => onChange(rows.filter((r) => r.id !== row.id))}
            className="text-slate-500 hover:text-rose-700"
            aria-label={`Remove ${row.target}`}
          >
            ✕
          </button>
        </div>
      ))}
      <button
        type="button"
        disabled={options.length === 0}
        onClick={() =>
          onChange([...rows, { id: Date.now(), target: options[0] ?? '', percent: '' }])
        }
        className="text-brand-700 hover:underline disabled:text-slate-400"
      >
        + Add
      </button>
    </fieldset>
  )
}

function CustomBuilder({
  sectors,
  symbols,
  value,
  onChange,
}: {
  sectors: string[]
  symbols: string[]
  value: CustomBuilderState
  onChange: (value: CustomBuilderState) => void
}) {
  return (
    <fieldset className="rounded-lg border border-slate-200 p-3">
      <legend className="px-1 text-sm font-medium text-slate-700">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={value.enabled}
            onChange={(event) => onChange({ ...value, enabled: event.target.checked })}
          />
          Custom scenario
        </label>
      </legend>
      {value.enabled && (
        <div className="grid gap-4 md:grid-cols-3">
          <div className="space-y-2 text-xs text-slate-600">
            <label className="block">
              Name
              <input
                value={value.name}
                onChange={(event) => onChange({ ...value, name: event.target.value })}
                className="mt-1 block w-full rounded-md border border-slate-300 px-2 py-1"
              />
            </label>
            <label className="block">
              Market move (%)
              <input
                inputMode="decimal"
                value={value.market}
                onChange={(event) => onChange({ ...value, market: event.target.value })}
                placeholder="e.g. -12"
                className="figure mt-1 block w-24 rounded-md border border-slate-300 px-2 py-1"
              />
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={value.betaScaled}
                onChange={(event) => onChange({ ...value, betaScaled: event.target.checked })}
              />
              Scale the market move by each holding&apos;s beta
            </label>
          </div>
          <ShockRows
            label="Sector shocks"
            options={sectors}
            rows={value.sectorRows}
            onChange={(sectorRows) => onChange({ ...value, sectorRows })}
          />
          <ShockRows
            label="Single-stock shocks"
            options={symbols}
            rows={value.symbolRows}
            onChange={(symbolRows) => onChange({ ...value, symbolRows })}
          />
          <p className="text-xs text-slate-500 md:col-span-3">
            The most specific rule wins: a stock shock overrides its sector, a sector shock
            overrides the market move. Shocks run from −100% to +500%.
          </p>
        </div>
      )}
    </fieldset>
  )
}

type CustomBuilderState = {
  enabled: boolean
  name: string
  market: string
  betaScaled: boolean
  sectorRows: ShockRow[]
  symbolRows: ShockRow[]
}

function buildCustom(state: CustomBuilderState): CustomScenarioInput | null {
  if (!state.enabled) return null
  const collect = (rows: ShockRow[]) =>
    Object.fromEntries(
      rows.flatMap((row) => {
        const shock = toShock(row.percent)
        return shock === null ? [] : [[row.target, shock]]
      }),
    ) as Record<string, number>
  return {
    name: state.name.trim() || 'Custom scenario',
    market_shock: toShock(state.market),
    beta_scaled: state.betaScaled,
    sector_shocks: collect(state.sectorRows),
    symbol_shocks: collect(state.symbolRows),
  }
}

function ResultRow({ result }: { result: StressResult }) {
  return (
    <tbody className="border-t border-slate-100">
      <tr className="align-top">
        <th scope="row" className="py-2 pr-3 font-normal">
          <details>
            <summary className="cursor-pointer font-medium text-slate-900">
              {result.scenario.name}
              {result.scenario.illustrative && (
                <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-xs font-normal text-amber-900">
                  illustrative
                </span>
              )}
            </summary>
            <p className="mt-1 text-xs text-slate-500">{result.scenario.description}</p>
            <table className="figure mt-2 w-full text-xs">
              <thead className="text-slate-500">
                <tr>
                  {['Holding', 'Value', 'Shock', 'Rule', 'P&L'].map((h, i) => (
                    <th
                      key={h}
                      scope="col"
                      className={`pr-3 font-medium ${i && i !== 3 ? 'text-right' : 'text-left'}`}
                    >
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {result.lines.map((line) => (
                  <tr key={line.symbol}>
                    <td className="pr-3 font-mono">{line.symbol}</td>
                    <td className="pr-3 text-right">{money(line.value_before)}</td>
                    <td className={`pr-3 text-right ${tone(line.shock)}`}>
                      {formatPercent(line.shock, 1)}
                    </td>
                    <td className="pr-3 font-sans text-slate-500">{line.rule}</td>
                    <td className={`text-right ${tone(Number(line.pnl))}`}>{money(line.pnl)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {result.notes.length > 0 && (
              <ul className="mt-1 text-xs text-amber-900">
                {result.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            )}
          </details>
        </th>
        <td className={`figure py-2 pr-3 text-right ${tone(Number(result.pnl))}`}>
          {money(result.pnl)}
        </td>
        <td className={`figure py-2 pr-3 text-right ${tone(result.pnl_pct)}`}>
          {formatPercent(result.pnl_pct)}
        </td>
        <td className="figure py-2 text-right text-slate-900">{money(result.total_value_after)}</td>
      </tr>
    </tbody>
  )
}

function StressResults({ report }: { report: StressReport }) {
  return (
    <div className="mt-5 space-y-4">
      {report.warnings.length > 0 && (
        <ul
          role="note"
          className="space-y-1 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900"
        >
          {report.warnings.map((w) => (
            <li key={w}>⚠ {w}</li>
          ))}
        </ul>
      )}
      {report.results.length > 0 && (
        <div className="relative overflow-x-auto">
          <table className="w-full text-left text-sm">
            <caption className="mb-2 text-left text-xs text-slate-500">
              Instant moves applied to the holdings of {report.as_of}; total value before:{' '}
              {money(report.total_value)} (cash {money(report.cash)} is unchanged). Click a scenario
              for the per-holding detail.
            </caption>
            <thead className="text-xs text-slate-500">
              <tr>
                <th scope="col" className="py-1 pr-3 font-medium">
                  Scenario
                </th>
                <th scope="col" className="py-1 pr-3 text-right font-medium">
                  P&amp;L
                </th>
                <th scope="col" className="py-1 pr-3 text-right font-medium">
                  % of value
                </th>
                <th scope="col" className="py-1 text-right font-medium">
                  Value after
                </th>
              </tr>
            </thead>
            {report.results.map((result) => (
              <ResultRow key={result.scenario.key} result={result} />
            ))}
          </table>
        </div>
      )}
      {report.risk_model_stresses.length > 0 && (
        <table className="w-full text-left text-sm">
          <caption className="mb-2 text-left text-xs text-slate-500">
            Risk-model stresses: how the parametric VaR changes if the risk model itself shifts.
          </caption>
          <thead className="text-xs text-slate-500">
            <tr>
              {['Stress', 'VaR before', 'VaR after', 'Change'].map((h, i) => (
                <th
                  key={h}
                  scope="col"
                  className={`py-1 pr-3 font-medium ${i ? 'text-right' : ''}`}
                >
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="figure">
            {report.risk_model_stresses.map((m) => (
              <tr key={m.key} className="border-t border-slate-100 align-top">
                <th scope="row" className="py-2 pr-3 font-sans font-normal">
                  <span className="font-medium text-slate-900">{m.name}</span>
                  <span className="block text-xs text-slate-500">
                    {m.description} ({(m.confidence * 100).toFixed(0)}%, {m.horizon_days}-day)
                  </span>
                </th>
                <td className="py-2 pr-3 text-right">{money(m.base_var_amount)}</td>
                <td className="py-2 pr-3 text-right text-rose-700">
                  {money(m.stressed_var_amount)}
                </td>
                <td className="py-2 text-right">{formatPercent(m.change_pct, 0)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {report.unavailable.length > 0 && (
        <ul className="space-y-1 text-xs text-slate-600">
          {report.unavailable.map((u) => (
            <li key={u}>Not run: {u}</li>
          ))}
        </ul>
      )}
      <div className="grid gap-4 text-xs text-slate-600 md:grid-cols-2">
        <div>
          <h4 className="font-medium tracking-wide text-slate-600 uppercase">Assumptions</h4>
          <ul className="mt-1 list-disc space-y-1 pl-4">
            {report.assumptions.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        </div>
        <div>
          <h4 className="font-medium tracking-wide text-amber-800 uppercase">Limitations</h4>
          <ul className="mt-1 list-disc space-y-1 pl-4">
            {report.limitations.map((l) => (
              <li key={l}>{l}</li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  )
}

export function StressPanel({ portfolioId }: { portfolioId: string }) {
  const library = useScenarios(portfolioId)
  const stress = useRunStress(portfolioId)
  const [unchecked, setUnchecked] = useState<Set<string>>(new Set())
  const [custom, setCustom] = useState<CustomBuilderState>({
    enabled: false,
    name: 'My scenario',
    market: '',
    betaScaled: true,
    sectorRows: [],
    symbolRows: [],
  })

  function toggle(key: string) {
    setUnchecked((current) => {
      const next = new Set(current)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    const keys = (library.data?.scenarios ?? []).map((s) => s.key).filter((k) => !unchecked.has(k))
    const customScenario = buildCustom(custom)
    if (keys.length === 0 && !customScenario) return
    stress.mutate({
      // With no keys and no custom scenario the API runs the whole library; here the user has
      // chosen, so the selection is always sent explicitly.
      scenario_keys: keys,
      custom: customScenario ? [customScenario] : [],
    })
  }

  const selected = (library.data?.scenarios ?? []).filter((s) => !unchecked.has(s.key)).length
  const nothingChosen = selected === 0 && !custom.enabled

  return (
    <Card title="Stress tests">
      {library.isPending && <p className="text-sm text-slate-500">Loading scenarios…</p>}
      {library.isError && <p className="text-sm text-slate-600">{library.error.message}</p>}
      {library.data && (
        <form onSubmit={submit} aria-label="Stress scenarios" className="space-y-4">
          <p className="text-xs text-slate-500">
            A stress test asks &ldquo;what if this happens?&rdquo; with no probability attached. VaR
            above asks &ldquo;how bad on a normal bad day?&rdquo;. Use both.
          </p>
          <ul className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
            {library.data.scenarios.map((s) => (
              <li key={s.key}>
                <label className="flex h-full gap-2 rounded-lg border border-slate-200 p-2 text-xs hover:bg-slate-50">
                  <input
                    type="checkbox"
                    checked={!unchecked.has(s.key)}
                    onChange={() => toggle(s.key)}
                  />
                  <span>
                    <span className="font-medium text-slate-900">{s.name}</span>
                    <span className="ml-1 text-slate-400">· {KIND_LABEL[s.kind]}</span>
                    <span className="block text-slate-500">{s.description}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
          <CustomBuilder
            sectors={library.data.all_sectors}
            symbols={library.data.symbols}
            value={custom}
            onChange={setCustom}
          />
          <button
            type="submit"
            disabled={stress.isPending || nothingChosen}
            className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-on-ink hover:bg-brand-700 disabled:opacity-60"
          >
            {stress.isPending ? 'Running…' : 'Run stress tests'}
          </button>
        </form>
      )}
      {stress.isError && (
        <p role="alert" className="mt-3 text-sm text-rose-700">
          {stress.error.message}
        </p>
      )}
      {stress.data && <StressResults report={stress.data} />}
    </Card>
  )
}
