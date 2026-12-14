import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as healthApi from '../../api/health'
import { ApiError } from '../../api/client'
import { renderRoute } from '../../test/renderWithProviders'

vi.mock('../../api/health')
const getLiveness = vi.mocked(healthApi.getLiveness)
const getReadiness = vi.mocked(healthApi.getReadiness)

const LIVE = {
  status: 'ok',
  app: 'Mini-Aladdin',
  version: '0.1.0',
  environment: 'development',
} as const

describe('SystemStatusPage', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  it('shows API and database details when everything is healthy', async () => {
    getLiveness.mockResolvedValue(LIVE)
    getReadiness.mockResolvedValue({
      status: 'ready',
      database: {
        status: 'up',
        latency_ms: 1.234,
        migration_revision: 'ea6c704b1cce',
        error: null,
      },
    })

    renderRoute('/status')

    const api = await screen.findByRole('region', { name: 'API' })
    expect(await within(api).findByText('Live')).toBeInTheDocument()
    expect(within(api).getByText('0.1.0')).toBeInTheDocument()

    const db = screen.getByRole('region', { name: 'Database' })
    expect(await within(db).findByText('Ready')).toBeInTheDocument()
    expect(within(db).getByText('1.23 ms')).toBeInTheDocument()
    expect(within(db).getByText('ea6c704b1cce')).toBeInTheDocument()
  })

  it('shows a not-ready database without hiding the live API', async () => {
    getLiveness.mockResolvedValue(LIVE)
    getReadiness.mockResolvedValue({
      status: 'not_ready',
      database: {
        status: 'down',
        latency_ms: null,
        migration_revision: null,
        error: 'OperationalError',
      },
    })

    renderRoute('/status')

    const db = await screen.findByRole('region', { name: 'Database' })
    expect(await within(db).findByText('Not ready')).toBeInTheDocument()
    expect(within(db).getByText('OperationalError')).toBeInTheDocument()
    expect(
      within(screen.getByRole('region', { name: 'API' })).getByText('Live'),
    ).toBeInTheDocument()
  })

  it('shows an accessible error when the API is unreachable', async () => {
    const networkError = new ApiError({
      message: 'Cannot reach the Mini-Aladdin API. Is the backend running?',
      status: null,
      code: 'NETWORK_ERROR',
    })
    getLiveness.mockRejectedValue(networkError)
    getReadiness.mockRejectedValue(networkError)

    renderRoute('/status')

    const alerts = await screen.findAllByRole('alert')
    expect(alerts).toHaveLength(2)
    expect(alerts[0]).toHaveTextContent('Is the backend running?')
    expect(screen.getByText('Unreachable')).toBeInTheDocument()
  })

  it('refresh button re-queries the backend', async () => {
    getLiveness.mockResolvedValue(LIVE)
    getReadiness.mockResolvedValue({
      status: 'ready',
      database: { status: 'up', latency_ms: 1, migration_revision: 'x', error: null },
    })
    renderRoute('/status')
    await screen.findByText('Ready')

    await userEvent.click(screen.getByRole('button', { name: 'Refresh' }))

    await vi.waitFor(() => expect(getLiveness).toHaveBeenCalledTimes(2))
    expect(getReadiness).toHaveBeenCalledTimes(2)
  })

  it('renders the not-found page for unknown routes', async () => {
    renderRoute('/no-such-page')
    expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument()
  })
})
