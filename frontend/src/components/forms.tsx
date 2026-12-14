import { type ReactNode, useId } from 'react'

import type { ApiError } from '../api/client'
import { PASSWORD_HINT } from '../auth/password'

export function TextField(props: {
  label: string
  type?: string
  value: string
  onChange: (value: string) => void
  autoComplete: string
  hint?: string
  /** What is wrong with this value. Announced, and tied to the input for screen readers. */
  error?: string | null
}) {
  const id = useId()
  const note = props.error ?? props.hint
  return (
    <div>
      <label htmlFor={id} className="text-sm font-medium text-slate-700">
        {props.label}
      </label>
      <input
        id={id}
        type={props.type ?? 'text'}
        required
        value={props.value}
        onChange={(event) => props.onChange(event.target.value)}
        autoComplete={props.autoComplete}
        aria-invalid={props.error ? true : undefined}
        aria-describedby={note ? `${id}-note` : undefined}
        className="mt-1 w-full rounded-lg border border-slate-300 bg-surface px-3 py-2 text-sm shadow-sm focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30 focus:outline-none aria-invalid:border-rose-500"
      />
      {note && (
        <p
          id={`${id}-note`}
          role={props.error ? 'alert' : undefined}
          className={`mt-1 text-xs ${props.error ? 'text-rose-700' : 'text-slate-500'}`}
        >
          {note}
        </p>
      )}
    </div>
  )
}

export function NewPasswordField(props: {
  label: string
  value: string
  onChange: (value: string) => void
  error: string | null
}) {
  return <TextField {...props} type="password" autoComplete="new-password" hint={PASSWORD_HINT} />
}

export function ErrorText({ error }: { error: ApiError | null }) {
  if (!error) return null
  return (
    <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">
      {error.message}
    </p>
  )
}

export function SubmitButton({ busy, children }: { busy: boolean; children: ReactNode }) {
  return (
    <button
      type="submit"
      disabled={busy}
      className="w-full rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-on-ink hover:bg-slate-700 focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:outline-none disabled:opacity-60"
    >
      {children}
    </button>
  )
}
