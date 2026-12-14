import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { apiClient, ApiError } from '../../api/client'
import { session } from '../../auth/session'
import { renderRoute, TEST_USER } from '../../test/renderWithProviders'

const TOKENS = { access_token: 'new-token', token_type: 'bearer', expires_in: 900 }

async function fillPasswords(current: string, next: string, repeat: string) {
  const user = userEvent.setup()
  await user.type(await screen.findByLabelText('Current password'), current)
  await user.type(screen.getByLabelText('New password'), next)
  await user.type(screen.getByLabelText('New password again'), repeat)
  await user.click(screen.getByRole('button', { name: 'Change password' }))
  return user
}

describe('SettingsPage', () => {
  beforeAll(() => import('./SettingsPage'))
  beforeEach(() => {
    vi.restoreAllMocks()
    localStorage.clear()
  })

  it('checks a new password before sending it', async () => {
    const post = vi.spyOn(apiClient, 'post')
    renderRoute('/settings')
    const user = await fillPasswords('old password!', 'short', 'shorter')
    expect(screen.getByText('Use at least 10 characters (this has 5).')).toBeInTheDocument()
    expect(screen.getByLabelText('New password')).toBeInvalid()
    expect(screen.getByText('The two new passwords are not the same.')).toBeInTheDocument()
    expect(post).not.toHaveBeenCalled()

    await user.type(screen.getByLabelText('New password'), ' but longer now')
    expect(screen.getByLabelText('New password')).toBeValid()
  })

  it('changes the password, goes on with the new session and empties the fields', async () => {
    const post = vi
      .spyOn(apiClient, 'post')
      .mockResolvedValue({ data: { ...TOKENS, user: TEST_USER } })
    renderRoute('/settings')
    await fillPasswords('old password!', 'a much longer one', 'a much longer one')
    expect(await screen.findByText(/Password changed/)).toBeInTheDocument()
    expect(post).toHaveBeenCalledWith('/auth/password', {
      current_password: 'old password!',
      new_password: 'a much longer one',
    })
    expect(session.accessToken()).toBe('new-token')
    expect(screen.getByLabelText('New password')).toHaveValue('')
  })

  it('shows a wrong current password from the server', async () => {
    vi.spyOn(apiClient, 'post').mockRejectedValue(
      new ApiError({ message: 'The current password is not right', status: 422, code: 'X' }),
    )
    renderRoute('/settings')
    await fillPasswords('wrong', 'a much longer one', 'a much longer one')
    expect(await screen.findByRole('alert')).toHaveTextContent('The current password is not right')
  })

  it('saves the name and shows it in the header', async () => {
    const user = userEvent.setup()
    vi.spyOn(apiClient, 'patch').mockResolvedValue({ data: { ...TEST_USER, full_name: 'A. Rao' } })
    renderRoute('/settings')
    const field = await screen.findByLabelText('Full name')
    await user.clear(field)
    await user.type(field, 'A. Rao')
    await user.click(screen.getByRole('button', { name: 'Save name' }))
    expect(await screen.findByText('A. Rao')).toBeInTheDocument()
    expect(session.accessToken()).toBe('test-access-token')
  })

  it('signs out everywhere and returns to login', async () => {
    const user = userEvent.setup()
    const post = vi.spyOn(apiClient, 'post').mockResolvedValue({ data: undefined })
    renderRoute('/settings')
    await user.click(await screen.findByRole('button', { name: 'Sign out everywhere' }))
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(post).toHaveBeenCalledWith('/auth/logout-all')
  })

  it('switches and remembers the theme', async () => {
    const user = userEvent.setup()
    renderRoute('/settings')
    await user.click(await screen.findByRole('button', { name: 'Dark' }))
    expect(document.documentElement.dataset.theme).toBe('dark')
    expect(localStorage.getItem('theme')).toBe('dark')
    expect(screen.getByRole('button', { name: 'Dark' })).toHaveAttribute('aria-pressed', 'true')
    await user.click(screen.getByRole('button', { name: 'Light' }))
    expect(document.documentElement.dataset.theme).toBe('light')
  })
})
