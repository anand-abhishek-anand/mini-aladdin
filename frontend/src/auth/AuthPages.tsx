import { type FormEvent, type ReactNode, useState } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router'

import { login, register } from '../api/auth'
import type { ApiError } from '../api/client'
import { ErrorText, NewPasswordField, SubmitButton, TextField } from '../components/forms'
import { passwordProblem } from './password'
import { useSession } from './session'

function AuthCard({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mx-auto mt-6 max-w-sm rounded-xl border border-slate-200 bg-surface p-6 shadow-sm">
      <h1 className="text-xl font-semibold text-slate-900">{title}</h1>
      {children}
    </div>
  )
}

function useRedirectTarget() {
  const location = useLocation()
  const from = (location.state as { from?: string } | null)?.from
  return from && from.startsWith('/') ? from : '/dashboard'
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
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)

  if (state.status === 'signed_in') return <Navigate to="/dashboard" replace />

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const found = passwordProblem(password)
    setProblem(found)
    if (found) return
    setBusy(true)
    setError(null)
    try {
      await register({ email, password, full_name: fullName })
      await login(email, password)
      void navigate('/dashboard', { replace: true })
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
        <NewPasswordField
          label="Password"
          value={password}
          onChange={setPassword}
          error={problem}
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
