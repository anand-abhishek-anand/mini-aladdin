import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'

import { changeName, changePassword, logoutEverywhere } from '../../api/auth'
import type { ApiError } from '../../api/client'
import { passwordProblem } from '../../auth/password'
import { useSession } from '../../auth/session'
import { Card } from '../../components/Card'
import { ErrorText, NewPasswordField, SubmitButton, TextField } from '../../components/forms'
import { Segmented } from '../../components/Segmented'
import { setTheme, useTheme } from '../../theme'

const THEMES = [
  { key: 'system', label: 'Same as device' },
  { key: 'light', label: 'Light' },
  { key: 'dark', label: 'Dark' },
] as const

function Done({ children }: { children: string }) {
  return (
    <p role="status" className="text-sm text-emerald-700">
      ✓ {children}
    </p>
  )
}

function NameForm({ current, email }: { current: string; email: string }) {
  const [name, setName] = useState(current)
  const save = useMutation<void, ApiError, string>({ mutationFn: (value) => changeName(value) })
  return (
    <Card title="Profile">
      <form
        className="max-w-sm space-y-4"
        onSubmit={(event) => {
          event.preventDefault()
          save.mutate(name)
        }}
      >
        <TextField label="Full name" value={name} onChange={setName} autoComplete="name" />
        <p className="text-sm text-slate-500">
          Email: <span className="break-all text-slate-900">{email}</span>
        </p>
        <ErrorText error={save.error} />
        {save.isSuccess && <Done>Name saved.</Done>}
        <SubmitButton busy={save.isPending}>Save name</SubmitButton>
      </form>
    </Card>
  )
}

const EMPTY = { current: '', next: '', repeat: '' }

function PasswordForm() {
  const [form, setForm] = useState(EMPTY)
  const [checked, setChecked] = useState(false)
  const save = useMutation<void, ApiError, typeof EMPTY>({
    mutationFn: (value) => changePassword(value.current, value.next),
    onSuccess: () => {
      setForm(EMPTY)
      setChecked(false)
    },
  })
  const short = passwordProblem(form.next)
  const different = form.next === form.repeat ? null : 'The two new passwords are not the same.'
  const set = (key: keyof typeof EMPTY) => (value: string) => setForm({ ...form, [key]: value })
  return (
    <Card title="Password">
      <form
        className="max-w-sm space-y-4"
        onSubmit={(event) => {
          event.preventDefault()
          setChecked(true) // complain only after a try, not on the first letter
          if (!short && !different) save.mutate(form)
        }}
      >
        <TextField
          label="Current password"
          type="password"
          value={form.current}
          onChange={set('current')}
          autoComplete="current-password"
        />
        <NewPasswordField
          label="New password"
          value={form.next}
          onChange={set('next')}
          error={checked ? short : null}
        />
        <TextField
          label="New password again"
          type="password"
          value={form.repeat}
          onChange={set('repeat')}
          autoComplete="new-password"
          error={checked ? different : null}
        />
        <ErrorText error={save.error} />
        {save.isSuccess && <Done>Password changed. Other browsers are signed out.</Done>}
        <SubmitButton busy={save.isPending}>Change password</SubmitButton>
      </form>
    </Card>
  )
}

function Sessions() {
  const leave = useMutation<void, ApiError>({ mutationFn: () => logoutEverywhere() })
  return (
    <Card title="Signed-in devices">
      <p className="text-sm text-slate-600">
        Ends your session in every browser, this one included. A browser that is open right now can
        keep working for up to 15 minutes. Access tokens for AI apps are separate:{' '}
        <Link to="/assistant/connect" className="font-medium text-brand-600 hover:underline">
          manage them here
        </Link>
        .
      </p>
      <div className="mt-4 space-y-3">
        <ErrorText error={leave.error} />
        <button
          type="button"
          disabled={leave.isPending}
          onClick={() => leave.mutate()}
          className="rounded-lg border border-rose-200 px-4 py-2 text-sm font-medium text-rose-700 hover:bg-rose-50 focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:outline-none disabled:opacity-60"
        >
          Sign out everywhere
        </button>
      </div>
    </Card>
  )
}

export function SettingsPage() {
  const state = useSession()
  const theme = useTheme()
  if (state.status !== 'signed_in') return null
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-slate-900">Settings</h1>
      <Card title="Appearance">
        <Segmented label="Theme" options={THEMES} value={theme} onChange={setTheme} />
        <p className="mt-2 text-xs text-slate-500">Saved in this browser.</p>
      </Card>
      <NameForm current={state.user.full_name} email={state.user.email} />
      <PasswordForm />
      <Sessions />
    </div>
  )
}
