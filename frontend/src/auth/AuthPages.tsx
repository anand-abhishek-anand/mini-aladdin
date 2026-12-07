import { type FormEvent, type ReactNode, useState } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router'

import { login, register } from '../api/auth'
import type { ApiError } from '../api/client'
import { useSession } from './session'

const MIN_PASSWORD = 10

const inputClass =
  'mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm shadow-sm focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30 focus:outline-none'

function AuthCard({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mx-auto mt-6 max-w-sm rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <h1 className="text-xl font-semibold text-slate-900">{title}</h1>
      {children}
    </div>
  )
}

function TextField(props: {
  label: string
  type?: string
  value: string
  onChange: (value: string) => void
  autoComplete: string
  hint?: string
}) {
  const id = `field-${props.label.toLowerCase().replace(/\W+/g, '-')}`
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
        aria-describedby={props.hint ? `${id}-hint` : undefined}
        className={inputClass}
      />
      {props.hint && (
        <p id={`${id}-hint`} className="mt-1 text-xs text-slate-500">
          {props.hint}
        </p>
      )}
    </div>
  )
}

function useRedirectTarget() {
  const location = useLocation()
  const from = (location.state as { from?: string } | null)?.from
  return from && from.startsWith('/') ? from : '/portfolios'
}

function SubmitButton({ busy, children }: { busy: boolean; children: ReactNode }) {
  return (
    <button
      type="submit"
      disabled={busy}
      className="w-full rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:outline-none disabled:opacity-60"
    >
      {children}
    </button>
  )
}

function ErrorText({ error }: { error: ApiError | null }) {
  if (!error) return null
  return (
    <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">
      {error.message}
    </p>
  )
}

export function LoginPage() {
  const state = useSession()
  const navigate = useNavigate()
  const target = useRedirectTarget()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)

  if (state.status === 'signed_in') return <Navigate to={target} replace />

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await login(email, password)
      void navigate(target, { replace: true })
    } catch (err) {
      setError(err as ApiError)
      setBusy(false)
    }
  }

  return (
    <AuthCard title="Sign in">
      <form onSubmit={(e) => void onSubmit(e)} className="mt-5 space-y-4">
        <TextField
          label="Email"
          type="email"
          value={email}
          onChange={setEmail}
          autoComplete="email"
        />
        <TextField
          label="Password"
          type="password"
          value={password}
          onChange={setPassword}
          autoComplete="current-password"
        />
        <ErrorText error={error} />
        <SubmitButton busy={busy}>{busy ? 'Signing in…' : 'Sign in'}</SubmitButton>
      </form>
      <p className="mt-4 text-sm text-slate-600">
        New here?{' '}
        <Link to="/register" className="font-medium text-brand-600 hover:underline">
          Create an account
        </Link>
      </p>
    </AuthCard>
  )
}

export function RegisterPage() {
  const state = useSession()
  const navigate = useNavigate()
  const [fullName, setFullName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)

  if (state.status === 'signed_in') return <Navigate to="/portfolios" replace />

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await register({ email, password, full_name: fullName })
      await login(email, password)
      void navigate('/portfolios', { replace: true })
    } catch (err) {
      setError(err as ApiError)
      setBusy(false)
    }
  }

  return (
    <AuthCard title="Create an account">
      <form onSubmit={(e) => void onSubmit(e)} className="mt-5 space-y-4">
        <TextField label="Full name" value={fullName} onChange={setFullName} autoComplete="name" />
        <TextField
          label="Email"
          type="email"
          value={email}
          onChange={setEmail}
          autoComplete="email"
        />
        <TextField
          label="Password"
          type="password"
          value={password}
          onChange={setPassword}
          autoComplete="new-password"
          hint={`At least ${MIN_PASSWORD} characters. A few unrelated words make a strong, memorable passphrase.`}
        />
        <ErrorText error={error} />
        <SubmitButton busy={busy}>{busy ? 'Creating…' : 'Create account'}</SubmitButton>
      </form>
      <p className="mt-4 text-sm text-slate-600">
        Already registered?{' '}
        <Link to="/login" className="font-medium text-brand-600 hover:underline">
          Sign in
        </Link>
      </p>
    </AuthCard>
  )
}
