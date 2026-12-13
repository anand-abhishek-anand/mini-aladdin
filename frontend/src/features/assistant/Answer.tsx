import { Link } from 'react-router'

import type { AnswerDetails, ChatMessage, ToolUse } from '../../types/api'

/** A word joiner after the minus, so a line never ends between "-" and "₹16,642". */
const keepSign = (text: string) => text.replaceAll('-₹', '-\u2060₹')
const words = (key: string) => key.replaceAll('_', ' ')

/** Tool results are nested JSON made for reading: show names and values, not brackets. */
function Data({ value }: { value: unknown }) {
  if (Array.isArray(value)) {
    if (value.length === 0) return <>none</>
    if (value.every((v) => typeof v !== 'object' || v === null)) return <>{value.join(', ')}</>
    return (
      <ul className="space-y-1">
        {value.map((item, i) => (
          <li key={i} className="border-l-2 border-slate-200 pl-2">
            <Data value={item} />
          </li>
        ))}
      </ul>
    )
  }
  if (typeof value === 'object' && value !== null) {
    return (
      <dl className="space-y-0.5">
        {Object.entries(value).map(([name, inner]) => {
          const nested = typeof inner === 'object' && inner !== null
          return (
            <div key={name} className={nested ? '' : 'flex flex-wrap gap-x-2'}>
              <dt className="text-slate-500">{words(name)}</dt>
              <dd className={nested ? 'pl-3 text-slate-800' : 'figure text-slate-800'}>
                <Data value={inner} />
              </dd>
            </div>
          )
        })}
      </dl>
    )
  }
  if (value === null || value === undefined) return <>—</>
  if (typeof value === 'boolean') return <>{value ? 'yes' : 'no'}</>
  return <>{String(value)}</>
}

function Tool({ tool }: { tool: ToolUse }) {
  return (
    <li>
      <details className="rounded-lg border border-slate-200 px-3 py-2">
        <summary className="cursor-pointer text-slate-700">
          <span className="font-medium">{tool.title}</span>{' '}
          <span className={tool.ok ? 'text-slate-500' : 'text-amber-800'}>
            {tool.ok ? '' : 'Not available: '}
            {keepSign(tool.summary)}
          </span>
        </summary>
        <div className="mt-2 max-h-80 overflow-auto text-xs">
          {Object.keys(tool.arguments).length > 0 && (
            <div className="mb-2 border-b border-slate-100 pb-2">
              <p className="text-slate-500">Asked with</p>
              <Data value={tool.arguments} />
            </div>
          )}
          <Data value={tool.data} />
        </div>
        {tool.ok && tool.link && (
          <Link to={tool.link} className="mt-2 inline-block text-xs text-brand-700 hover:underline">
            Open the page this comes from →
          </Link>
        )}
      </details>
    </li>
  )
}

/** Says what was checked, and no more than that. */
function Check({ details }: { details: AnswerDetails }) {
  if (!details.verified) {
    return (
      <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900">
        The AI&apos;s own wording was not shown, because it failed the check
        {details.unsupported.length > 0 &&
          ` (no source for ${details.unsupported.map((u) => `“${u}”`).join(', ')})`}
        . The text above is what the tools reported.
      </p>
    )
  }
  const n = details.numbers_checked
  return (
    <p className="text-xs text-slate-500">
      {n === 0
        ? 'This answer contains no figures to check.'
        : `${n} ${n === 1 ? 'figure' : 'figures'} found in the results below. The check cannot tell whether each one has the right label, so compare anything important.`}
    </p>
  )
}

export function Message({ message }: { message: ChatMessage }) {
  if (message.role === 'USER') {
    return (
      <div className="ml-auto w-fit max-w-[85%] rounded-xl bg-brand-50 px-4 py-2 text-sm break-words whitespace-pre-line text-slate-900">
        <span className="sr-only">You asked: </span>
        {message.content}
      </div>
    )
  }
  const details = message.details
  return (
    <article aria-label="Answer" className="space-y-3 text-sm">
      {/* Plain text on purpose: a document must not be able to put a link or image here. */}
      <p className="leading-relaxed break-words whitespace-pre-line text-slate-900">
        {keepSign(message.content)}
      </p>
      {details && (
        <>
          <Check details={details} />
          {details.sources.length > 0 && (
            <section aria-label="Sources">
              <h3 className="text-xs font-semibold text-slate-600">Sources</h3>
              <ol className="mt-1 space-y-1">
                {details.sources.map((s) => (
                  <li key={s.number}>
                    <details className="rounded-lg border border-slate-200 px-3 py-2">
                      <summary className="cursor-pointer text-slate-700">
                        [{s.number}] <span className="font-medium">{s.title}</span>
                        <span className="text-slate-500">
                          {s.heading && s.heading !== s.title && ` · ${s.heading}`}
                          {s.page !== null && ` · page ${s.page}`}
                          {s.shared ? ' · course note' : ' · your file'}
                        </span>
                      </summary>
                      <p className="mt-2 max-h-60 overflow-auto text-xs break-words whitespace-pre-line text-slate-700">
                        {s.text}
                      </p>
                    </details>
                  </li>
                ))}
              </ol>
            </section>
          )}
          {details.tools.length > 0 && (
            <section aria-label="Results used">
              <h3 className="text-xs font-semibold text-slate-600">Results used</h3>
              <ul className="mt-1 space-y-1">
                {details.tools.map((tool, i) => (
                  <Tool key={i} tool={tool} />
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </article>
  )
}
