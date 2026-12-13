import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '../../api/assistant'
import { ApiError } from '../../api/client'
import * as portfolioApi from '../../api/portfolios'
import { renderRoute } from '../../test/renderWithProviders'
import type { AnswerDetails, Conversation, LibraryDocument, Portfolio } from '../../types/api'

vi.mock('../../api/assistant')
vi.mock('../../api/portfolios')
const mocked = vi.mocked(api)

const DETAILS: AnswerDetails = {
  verified: true,
  numbers_checked: 1,
  unsupported: [],
  model: 'gemini-x',
  tools: [
    {
      name: 'calculate_value_at_risk',
      title: 'Value at Risk',
      arguments: { confidence_percent: 95 },
      ok: true,
      summary: 'The 95% VaR is ₹9,800.',
      data: { methods: { historical: { var: '₹9,800' } }, notes: [] },
      link: '/portfolios/p-1/risk',
    },
  ],
  sources: [
    {
      number: 1,
      document_id: 'd-1',
      title: 'Report',
      heading: 'Debt',
      page: 4,
      text: 'See <img src=x> [click](http://evil.example)',
      shared: false,
    },
  ],
}

function conversation(content: string, details: AnswerDetails = DETAILS): Conversation {
  const created_at = '2026-12-14T05:00:00Z'
  return {
    id: 'c-1',
    title: 'What is my VaR?',
    portfolio_id: 'p-1',
    updated_at: created_at,
    messages: [
      { id: 1, role: 'USER', content: 'What is my VaR?', created_at, details: null },
      { id: 2, role: 'ASSISTANT', content, created_at, details },
    ],
  }
}

const READY = {
  available: true,
  provider: 'Google Gemini',
  model: 'gemini-x',
  message: null,
  data_notice: 'Sent to Google Gemini.',
}

beforeAll(async () => {
  await Promise.all([import('./AssistantPage'), import('./DocumentsPage'), import('./ConnectPage')])
})

beforeEach(() => {
  vi.resetAllMocks()
  mocked.getAssistantStatus.mockResolvedValue(READY)
  mocked.listConversations.mockResolvedValue([])
  mocked.listDocuments.mockResolvedValue([])
  mocked.listTokens.mockResolvedValue([])
  vi.mocked(portfolioApi.listPortfolios).mockResolvedValue([
    { id: 'p-1', name: 'Core India' } as Portfolio,
    { id: 'p-2', name: 'Tax saver' } as Portfolio,
  ])
})

async function askQuestion() {
  const user = userEvent.setup()
  await screen.findByRole('option', { name: 'Core India' })
  await user.type(screen.getByLabelText('Your question'), 'What is my VaR?{Enter}')
  return user
}

describe('asking', () => {
  it('sends the question with the chosen portfolio and shows results and sources', async () => {
    mocked.ask.mockResolvedValue(conversation('Your VaR is ₹9,800 [1].'))
    renderRoute('/assistant')
    expect(await screen.findByText('Sent to Google Gemini.')).toBeInTheDocument()
    await askQuestion()

    const answer = await screen.findByRole('article', { name: 'Answer' })
    expect(mocked.ask.mock.calls[0]?.[0]).toEqual({
      question: 'What is my VaR?',
      portfolio_id: 'p-1',
      conversation_id: null,
    })
    expect(within(answer).getByText('Your VaR is ₹9,800 [1].')).toBeInTheDocument()
    expect(within(answer).getByText(/1 figure found in the results below/)).toBeInTheDocument()
    const tools = within(answer).getByRole('region', { name: 'Results used' })
    expect(within(tools).getByText('₹9,800')).toBeInTheDocument()
    expect(within(tools).getByRole('link', { hidden: true })).toHaveAttribute(
      'href',
      '/portfolios/p-1/risk',
    )
    // Document text stays text: no image, no link.
    const sources = within(answer).getByRole('region', { name: 'Sources' })
    expect(sources).toHaveTextContent('page 4 · your file')
    expect(sources.querySelector('img, a')).toBeNull()
    expect(screen.getByLabelText('Your question')).toHaveValue('')
  })

  it('says when the wording of the AI was replaced', async () => {
    mocked.ask.mockResolvedValue(
      conversation('The 95% VaR is ₹9,800.', {
        ...DETAILS,
        verified: false,
        unsupported: ['₹12,000'],
        sources: [],
      }),
    )
    renderRoute('/assistant')
    await askQuestion()
    expect(await screen.findByText(/own wording was not shown/)).toHaveTextContent('“₹12,000”')
  })

  it('keeps the question when the call fails', async () => {
    mocked.ask.mockRejectedValue(
      new ApiError({ message: 'Google limit reached', status: 503, code: 'LLM_RATE_LIMITED' }),
    )
    renderRoute('/assistant')
    await askQuestion()
    expect(await screen.findByRole('alert')).toHaveTextContent('Google limit reached')
    expect(screen.getByLabelText('Your question')).toHaveValue('What is my VaR?')
  })

  it('explains the setup when there is no key', async () => {
    mocked.getAssistantStatus.mockResolvedValue({ ...READY, available: false, message: 'No key' })
    renderRoute('/assistant')
    expect(await screen.findByText('The assistant is not set up yet')).toBeInTheDocument()
    expect(screen.queryByLabelText('Your question')).not.toBeInTheDocument()
  })

  it('opens and deletes an earlier conversation', async () => {
    const stored = conversation('Stored answer.')
    mocked.listConversations.mockResolvedValue([stored])
    mocked.getConversation.mockResolvedValue(stored)
    mocked.deleteConversation.mockResolvedValue(undefined)
    renderRoute('/assistant')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'What is my VaR?' }))
    expect(await screen.findByText('Stored answer.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /^Delete conversation/ }))
    expect(mocked.deleteConversation).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Delete for good?' }))
    expect(mocked.deleteConversation.mock.calls[0]?.[0]).toBe('c-1')
    expect(screen.queryByText('Stored answer.')).not.toBeInTheDocument()
  })
})

it('uploads, lists and separates documents', async () => {
  const document = (id: string, title: string, shared: boolean): LibraryDocument => ({
    id,
    title,
    shared,
    filename: `${title}.pdf`,
    media_type: 'application/pdf',
    size_bytes: 2048,
    pages: 3,
    chunk_count: 1,
    created_at: '2026-12-14T05:00:00Z',
  })
  const mine = document('d-1', 'Report', false)
  mocked.listDocuments.mockResolvedValue([mine, document('d-2', 'Value at Risk', true)])
  mocked.uploadDocument.mockResolvedValue(mine)
  renderRoute('/assistant/documents')
  const files = await screen.findByRole('list', { name: 'Your files' })
  expect(await within(files).findByText('Report')).toBeInTheDocument()
  expect(files).toHaveTextContent('3 pages · 1 passage · 2 KB')
  expect(within(files).queryByText('Value at Risk')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Delete Value at Risk' })).not.toBeInTheDocument()

  const user = userEvent.setup()
  const input = screen.getByLabelText(/Add a PDF/)
  await user.upload(input, new File(['x'.repeat(5 * 1_048_576 + 1)], 'big.pdf'))
  expect(screen.getByRole('alert')).toHaveTextContent('The limit is 5 MB')
  expect(mocked.uploadDocument).not.toHaveBeenCalled()
  const good = new File(['hello'], 'good.pdf')
  await user.upload(input, good)
  expect(mocked.uploadDocument.mock.calls[0]?.[0]).toBe(good)
})

it('shows a new token once and revokes it', async () => {
  const info = {
    id: 't-1',
    name: 'Laptop',
    prefix: 'mat_abc',
    created_at: '2026-12-14T05:00:00Z',
    expires_at: '2027-03-14T05:00:00Z',
    last_used_at: null,
  }
  mocked.createToken.mockResolvedValue({ ...info, token: 'mat_abcdef' })
  mocked.revokeToken.mockResolvedValue(undefined)
  renderRoute('/assistant/connect')
  expect(await screen.findByText('No active tokens.')).toBeInTheDocument()
  mocked.listTokens.mockResolvedValue([info])
  const user = userEvent.setup()
  await user.type(screen.getByLabelText('Name'), 'Laptop')
  await user.click(screen.getByRole('button', { name: 'Create token' }))
  expect(mocked.createToken.mock.calls[0]?.[0]).toEqual({ name: 'Laptop', days: 90 })
  expect(await screen.findByText('mat_abcdef')).toBeInTheDocument()
  await user.click(await screen.findByRole('button', { name: 'Revoke Laptop' }))
  expect(mocked.revokeToken.mock.calls[0]?.[0]).toBe('t-1')
  expect(screen.queryByText('mat_abcdef')).not.toBeInTheDocument()
})
