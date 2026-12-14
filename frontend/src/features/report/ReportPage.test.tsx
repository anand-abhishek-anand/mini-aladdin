import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AxiosError } from 'axios'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { apiClient } from '../../api/client'
import { renderRoute } from '../../test/renderWithProviders'
import type { ReportContents } from '../../types/api'

const CONTENTS: ReportContents = {
  portfolio_id: 'p-1',
  portfolio_name: 'Core India',
  sections: [
    {
      key: 'var',
      title: 'Value at Risk',
      included: true,
      detail: 'Saved run',
      created_at: '2026-12-10T10:00:00Z',
      outdated: true,
      link: '/portfolios/p-1/risk',
    },
    {
      key: 'optimization',
      title: 'Optimisation',
      included: false,
      detail: 'No run yet',
      created_at: null,
      outdated: false,
      link: '/portfolios/p-1/optimization',
    },
  ],
}

describe('ReportPage', () => {
  beforeAll(() => import('./ReportPage'))
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('shows what is missing or outdated and downloads the chosen format', async () => {
    const user = userEvent.setup()
    URL.createObjectURL = vi.fn(() => 'blob:x')
    URL.revokeObjectURL = vi.fn()
    let saved = ''
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      saved = this.download
    })
    const get = vi.spyOn(apiClient, 'get').mockImplementation(async (url) =>
      url.endsWith('/contents')
        ? { data: CONTENTS }
        : {
            data: new Blob(['x']),
            headers: { 'content-disposition': 'attachment; filename="core-india-report.xlsx"' },
          },
    )
    renderRoute('/portfolios/p-1/report')
    expect(await screen.findByText(/Made before your latest transactions/)).toBeInTheDocument()
    expect(screen.getByText('No run yet')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Go there: Optimisation' })).toHaveAttribute(
      'href',
      '/portfolios/p-1/optimization',
    )

    await user.click(screen.getByRole('button', { name: /Excel/ }))
    expect(await screen.findByText('✓ Downloaded.')).toBeInTheDocument()
    expect(get.mock.lastCall?.[1]).toMatchObject({ params: { format: 'xlsx' } })
    expect(saved).toBe('core-india-report.xlsx')
  })

  it('shows the real reason when a download fails, although it arrives as a file', async () => {
    const user = userEvent.setup()
    const reason = { error: { code: 'X', message: 'No price for TCS.NS', details: {} } }
    vi.spyOn(apiClient.defaults, 'adapter', 'get').mockReturnValue(async (config) => {
      if (config.url?.endsWith('/contents')) {
        return { data: CONTENTS, status: 200, statusText: '', headers: {}, config }
      }
      const response = {
        data: new Blob([JSON.stringify(reason)]),
        status: 422,
        statusText: '',
        headers: {},
        config,
      }
      throw new AxiosError('failed', undefined, config, null, response)
    })
    renderRoute('/portfolios/p-1/report')
    await user.click(await screen.findByRole('button', { name: /PDF/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('No price for TCS.NS')
  })
})
