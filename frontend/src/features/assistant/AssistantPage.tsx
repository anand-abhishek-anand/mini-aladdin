import { type FormEvent, type ReactNode, useEffect, useRef, useState } from 'react'
import { NavLink, Outlet } from 'react-router'

import { Card } from '../../components/Card'
import type { Conversation } from '../../types/api'
import { formatDateTimeIST } from '../../utils/format'
import { usePortfolios } from '../portfolio/usePortfolios'
import { Message } from './Answer'
import {
  useAsk,
  useAssistantStatus,
  useConversation,
  useConversations,
  useDeleteConversation,
} from './useAssistant'

const TABS = [
  { to: '/assistant', label: 'Ask', end: true },
  { to: '/assistant/documents', label: 'Documents', end: false },
  { to: '/assistant/connect', label: 'Connect other AI apps', end: false },
] as const

const EXAMPLES = [
  'How is my portfolio doing compared with the NIFTY 50?',
  'How much could I lose in a bad month?',
  'Why does the optimiser shrink the covariance matrix?',
]

export function ErrorNote({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-800">
      {children}
    </p>
  )
}

export function AssistantLayout() {
  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-semibold text-slate-900">AI Assistant</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          Ask about your portfolios or the course notes. The figures come from this app&apos;s own
          calculations; the AI chooses which to look up and explains them. It cannot record or
          change transactions.
        </p>
        <nav aria-label="Assistant" className="mt-4 flex gap-5 border-b border-slate-200 text-sm">
          {TABS.map((tab) => (
            <NavLink
              key={tab.to}
              to={tab.to}
              end={tab.end}
              className={({ isActive }) =>
                `-mb-px border-b-2 pb-2 font-medium ${
                  isActive
                    ? 'border-brand-600 text-slate-900'
                    : 'border-transparent text-slate-600 hover:text-slate-900'
                }`
              }
            >
              {tab.label}
            </NavLink>
          ))}
        </nav>
      </header>
      <Outlet />
    </div>
  )
}

function History({
  current,
  onOpen,
  onDeleted,
}: {
  current: string | null
  onOpen: (id: string | null) => void
  onDeleted: (id: string) => void
}) {
  const conversations = useConversations()
  const remove = useDeleteConversation()
  const [confirming, setConfirming] = useState<string | null>(null)
  return (
    <Card
      title="Conversations"
      aside={
        <button
          type="button"
          onClick={() => onOpen(null)}
          className="text-xs font-medium text-brand-700 hover:underline"
        >
          New
        </button>
      }
    >
      {conversations.isError && <ErrorNote>{conversations.error.message}</ErrorNote>}
      {remove.isError && <ErrorNote>{remove.error.message}</ErrorNote>}
      {conversations.data?.length === 0 && (
        <p className="text-xs text-slate-500">Your questions are kept here.</p>
      )}
      <ul className="max-h-96 space-y-2 overflow-y-auto">
        {conversations.data?.map((c) => (
          <li key={c.id} className="text-xs">
            <button
              type="button"
              aria-current={c.id === current}
              onClick={() => onOpen(c.id)}
              className={`block w-full text-left break-words hover:underline ${
                c.id === current ? 'font-semibold text-slate-900' : 'text-slate-700'
              }`}
            >
              {c.title}
            </button>
            <span className="text-slate-500">{formatDateTimeIST(c.updated_at)}</span>
            {' · '}
            {confirming === c.id ? (
              <button
                type="button"
                onClick={() =>
                  remove.mutate(c.id, {
                    onSuccess: () => {
                      setConfirming(null)
                      onDeleted(c.id)
                    },
                  })
                }
                className="font-medium text-rose-700 hover:underline"
              >
                Delete for good?
              </button>
            ) : (
              <button
                type="button"
                aria-label={`Delete conversation ${c.title}`}
                onClick={() => setConfirming(c.id)}
                className="text-slate-500 hover:underline"
              >
                Delete
              </button>
            )}
          </li>
        ))}
      </ul>
    </Card>
  )
}

function Composer({
  conversation,
  pending,
  onAsk,
  initialPortfolio,
}: {
  conversation: Conversation | undefined
  pending: boolean
  onAsk: (question: string, portfolioId: string | null, done: () => void) => void
  initialPortfolio: string | null
}) {
  const portfolios = usePortfolios()
  const [question, setQuestion] = useState('')
  const [chosen, setChosen] = useState<string | null>(initialPortfolio)
  const portfolioId = chosen ?? portfolios.data?.[0]?.id ?? ''
  const ready = question.trim().length >= 2 && !pending

  function submit(event?: FormEvent) {
    event?.preventDefault()
    if (ready) onAsk(question.trim(), portfolioId || null, () => setQuestion(''))
  }

  return (
    <form onSubmit={submit} aria-label="Ask a question" className="space-y-3">
      {!conversation && (
        <ul className="flex flex-wrap gap-2">
          {EXAMPLES.map((example) => (
            <li key={example}>
              <button
                type="button"
                onClick={() => setQuestion(example)}
                className="rounded-full bg-slate-100 px-3 py-1 text-xs text-slate-700 hover:bg-slate-200"
              >
                {example}
              </button>
            </li>
          ))}
        </ul>
      )}
      <textarea
        aria-label="Your question"
        rows={3}
        maxLength={1000}
        value={question}
        onChange={(event) => setQuestion(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault()
            submit()
          }
        }}
        placeholder="Ask a question…"
        className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
      />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <label className="text-xs text-slate-600">
          “My portfolio” means{' '}
          <select
            value={portfolioId}
            onChange={(event) => setChosen(event.target.value)}
            className="rounded-md border border-slate-300 bg-surface px-2 py-1"
          >
            {!portfolios.data?.length && <option value="">no portfolio yet</option>}
            {portfolios.data?.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        <button
          type="submit"
          disabled={!ready}
          className="rounded-md bg-brand-600 px-4 py-2 text-sm font-medium text-on-ink hover:bg-brand-700 disabled:opacity-50"
        >
          {pending ? 'Working…' : 'Ask'}
        </button>
      </div>
    </form>
  )
}

export function AskPage() {
  const status = useAssistantStatus()
  const [opened, setOpened] = useState<string | null>(null)
  const conversation = useConversation(opened)
  const ask = useAsk()
  const end = useRef<HTMLDivElement>(null)
  const shown = opened ? conversation.data : undefined
  const count = shown?.messages.length ?? 0

  useEffect(() => {
    if (count > 2 || ask.isPending) end.current?.scrollIntoView?.({ block: 'nearest' })
  }, [count, ask.isPending])

  function open(id: string | null) {
    ask.reset()
    setOpened(id)
  }

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_16rem]">
      <Card title={shown?.title ?? 'Ask'}>
        <div className="space-y-6">
          {status.isError && <ErrorNote>{status.error.message}</ErrorNote>}
          {status.data && !status.data.available && (
            <div className="rounded-lg bg-amber-50 p-4 text-sm text-amber-900">
              <p className="font-medium">The assistant is not set up yet</p>
              <ol className="mt-2 list-decimal space-y-1 pl-5">
                <li>Create a free key at aistudio.google.com/apikey.</li>
                <li>
                  Put <code>GEMINI_API_KEY=your-key</code> in the <code>.env</code> file in the
                  project folder.
                </li>
                <li>
                  Run <code>docker compose up -d backend</code>.
                </li>
              </ol>
              <p className="mt-2">Documents and connections to other AI apps work without it.</p>
            </div>
          )}

          {conversation.isError && opened && <ErrorNote>{conversation.error.message}</ErrorNote>}
          {opened && conversation.isPending && <p className="text-sm text-slate-500">Loading…</p>}
          {shown?.messages.map((m) => (
            <Message key={m.id} message={m} />
          ))}
          {ask.isPending && (
            <div className="space-y-3">
              <p className="ml-auto w-fit max-w-[85%] rounded-xl bg-brand-50 px-4 py-2 text-sm break-words whitespace-pre-line text-slate-900">
                {ask.variables.question}
              </p>
              <p role="status" className="animate-pulse text-sm text-slate-500">
                Looking things up and checking the answer. This can take a minute.
              </p>
            </div>
          )}
          {ask.isError && <ErrorNote>{ask.error.message}</ErrorNote>}
          <div ref={end} />

          {status.data?.available && (
            <>
              <Composer
                key={opened ?? 'new'}
                conversation={shown}
                initialPortfolio={shown?.portfolio_id ?? null}
                pending={ask.isPending || (opened !== null && conversation.isPending)}
                onAsk={(question, portfolioId, done) =>
                  ask.mutate(
                    { question, portfolio_id: portfolioId, conversation_id: opened },
                    {
                      onSuccess: (c) => {
                        done()
                        setOpened(c.id)
                      },
                    },
                  )
                }
              />
              <p className="text-xs text-slate-500">{status.data.data_notice}</p>
            </>
          )}
        </div>
      </Card>
      <History
        current={opened}
        onOpen={open}
        onDeleted={(id) => {
          if (id === opened) open(null)
        }}
      />
    </div>
  )
}
