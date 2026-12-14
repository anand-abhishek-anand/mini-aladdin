import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as authApi from '../api/auth'
import { apiClient, ApiError } from '../api/client'
import * as portfolioApi from '../api/portfolios'
import * as reportsApi from '../api/reports'
import { renderRoute, TEST_USER } from '../test/renderWithProviders'
import { session } from './session'

vi.mock('../api/portfolios')
vi.mock('../api/reports')

describe('auth routing', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    vi.mocked(portfolioApi.listPortfolios).mockResolvedValue([])
    vi.mocked(portfolioApi.listBenchmarks).mockResolvedValue([])
    vi.mocked(reportsApi.getDashboard).mockResolvedValue({
      totals: {
        total_value: '0',
        cash: '0',
        net_contributions: '0',
        total_pnl: '0',
        unvalued: [],
      },
      portfolios: [],
    })
  })

  it('sends signed-out users to login, then back to where they were going', async () => {
    const user = userEvent.setup()
    const login = vi.spyOn(authApi, 'login').mockImplementation(async () => {
      session.signIn(TEST_USER, 'fresh-token')
      return TEST_USER
    })
    const { router } = renderRoute('/portfolios', { signedIn: false })

    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    await user.type(screen.getByLabelText('Email'), 'asha@example.com')
    await user.type(screen.getByLabelText('Password'), 'correct horse battery')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(login).toHaveBeenCalledWith('asha@example.com', 'correct horse battery')
    expect(await screen.findByRole('heading', { name: 'Portfolios' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/portfolios')
    expect(screen.getByRole('button', { name: 'Sign out' })).toBeInTheDocument()
  })

  it('shows the server message for bad credentials', async () => {
    const user = userEvent.setup()
    vi.spyOn(authApi, 'login').mockRejectedValue(
      new ApiError({
        message: 'Invalid email or password',
        status: 401,
        code: 'INVALID_CREDENTIALS',
      }),
    )
    renderRoute('/login', { signedIn: false })
    await user.type(await screen.findByLabelText('Email'), 'asha@example.com')
    await user.type(screen.getByLabelText('Password'), 'wrong-wrong-wrong')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid email or password')
  })

  it('registers and signs straight in', async () => {
    const user = userEvent.setup()
    const register = vi.spyOn(authApi, 'register').mockResolvedValue(TEST_USER)
    vi.spyOn(authApi, 'login').mockImplementation(async () => {
      session.signIn(TEST_USER, 't')
      return TEST_USER
    })
    renderRoute('/register', { signedIn: false })
    await user.type(await screen.findByLabelText('Full name'), 'Asha Rao')
    await user.type(screen.getByLabelText('Email'), 'asha@example.com')
    await user.type(screen.getByLabelText('Password'), 'correct horse battery')
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    expect(register).toHaveBeenCalledWith({
      email: 'asha@example.com',
      password: 'correct horse battery',
      full_name: 'Asha Rao',
    })
    expect(await screen.findByRole('heading', { name: 'Dashboard' })).toBeInTheDocument()
  })

  it('refuses a short password before sending it', async () => {
    const user = userEvent.setup()
    const register = vi.spyOn(authApi, 'register')
    renderRoute('/register', { signedIn: false })
    await user.type(await screen.findByLabelText('Full name'), 'Asha Rao')
    await user.type(screen.getByLabelText('Email'), 'asha@example.com')
    await user.type(screen.getByLabelText('Password'), 'short')
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Use at least 10 characters (this has 5).')
    expect(register).not.toHaveBeenCalled()
  })

  it('hides signed-in navigation from visitors', async () => {
    renderRoute('/', { signedIn: false })
    expect(await screen.findByRole('link', { name: 'Sign in' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Portfolios' })).not.toBeInTheDocument()
  })
})

describe('refreshSession', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    session.reset()
  })

  it('shares one request between concurrent callers (cookie rotation would flag a second)', async () => {
    const post = vi.spyOn(apiClient, 'post').mockResolvedValue({
      data: { access_token: 'new', token_type: 'bearer', expires_in: 900, user: TEST_USER },
    })
    const results = await Promise.all([authApi.refreshSession(), authApi.refreshSession()])
    expect(results).toEqual([true, true])
    expect(post).toHaveBeenCalledTimes(1)
    expect(session.accessToken()).toBe('new')
  })

  it('signs out when the cookie is rejected', async () => {
    vi.spyOn(apiClient, 'post').mockRejectedValue(new Error('401'))
    expect(await authApi.refreshSession()).toBe(false)
    expect(session.get().status).toBe('signed_out')
  })
})
