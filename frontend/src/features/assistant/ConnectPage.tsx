import { type FormEvent, useState } from 'react'

import { Card } from '../../components/Card'
import { formatDateTimeIST } from '../../utils/format'
import { ErrorNote } from './AssistantPage'
import { useCreateToken, useRevokeToken, useTokens } from './useAssistant'

const DAYS = [7, 30, 90, 365]
const PLACEHOLDER = 'YOUR-TOKEN'

const httpConfig = () =>
  JSON.stringify(
    {
      servers: {
        'mini-aladdin': {
          type: 'http',
          url: `${window.location.origin}/api/v1/mcp`,
          headers: { Authorization: `Bearer ${PLACEHOLDER}` },
        },
      },
    },
    null,
    2,
  )

const FOLDER = 'C:\\path\\to\\mini-aladdin\\backend'
const localConfig = JSON.stringify(
  {
    mcpServers: {
      'mini-aladdin': {
        command: `${FOLDER}\\.venv\\Scripts\\python.exe`,
        args: ['-m', 'app.ai.mcp.server'],
        env: { PYTHONPATH: FOLDER, MINI_ALADDIN_TOKEN: PLACEHOLDER },
      },
    },
  },
  null,
  2,
)

function Copy({ text, label }: { text: string; label: string }) {
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle')
  return (
    <button
      type="button"
      aria-label={label}
      onClick={() =>
        // Rejected when the browser blocks clipboard access: the text can still be selected.
        void navigator.clipboard.writeText(text).then(
          () => setState('copied'),
          () => setState('failed'),
        )
      }
      className="text-xs font-medium text-brand-700 hover:underline"
    >
      {state === 'copied' ? 'Copied' : state === 'failed' ? 'Select and copy it by hand' : 'Copy'}
    </button>
  )
}

function Config({ title, hint, text }: { title: string; hint: string; text: string }) {
  return (
    <div>
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="text-sm font-medium text-slate-800">{title}</h3>
        <Copy text={text} label={`Copy: ${title}`} />
      </div>
      <p className="mt-1 text-xs text-slate-500">{hint}</p>
      <pre className="mt-2 overflow-x-auto rounded-lg bg-header p-3 text-xs text-header-ink">
        {text}
      </pre>
    </div>
  )
}

export function ConnectPage() {
  const tokens = useTokens()
  const create = useCreateToken()
  const revoke = useRevokeToken()
  const [name, setName] = useState('')
  const [days, setDays] = useState(90)

  function submit(event: FormEvent) {
    event.preventDefault()
    create.mutate({ name: name.trim(), days }, { onSuccess: () => setName('') })
  }

  return (
    <div className="space-y-6">
      <Card title="Access tokens">
        <div className="space-y-4 text-sm">
          <p className="max-w-3xl text-slate-600">
            Other AI apps can use the same tools as the assistant through MCP (Model Context
            Protocol). A token lets one app look up your portfolios, search your documents and run
            calculations. It cannot change or delete anything, and it does not open the rest of this
            app. What the app does with your figures is up to its maker.
          </p>
          <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
            <label className="text-xs text-slate-600">
              Name
              <input
                value={name}
                maxLength={80}
                placeholder="VS Code on my laptop"
                onChange={(event) => setName(event.target.value)}
                className="mt-1 block w-60 rounded-md border border-slate-300 px-2 py-1 text-sm"
              />
            </label>
            <label className="text-xs text-slate-600">
              Expires after
              <select
                value={days}
                onChange={(event) => setDays(Number(event.target.value))}
                className="mt-1 block rounded-md border border-slate-300 bg-surface px-2 py-1 text-sm"
              >
                {DAYS.map((d) => (
                  <option key={d} value={d}>
                    {d} days
                  </option>
                ))}
              </select>
            </label>
            <button
              type="submit"
              disabled={!name.trim() || create.isPending}
              className="rounded-md bg-brand-600 px-3 py-1.5 text-sm font-medium text-on-ink hover:bg-brand-700 disabled:opacity-50"
            >
              Create token
            </button>
          </form>
          {create.isError && <ErrorNote>{create.error.message}</ErrorNote>}
          {create.data && (
            <div role="status" className="rounded-lg bg-emerald-50 p-3 text-emerald-900">
              <p className="font-medium">Copy this token now. It will not be shown again.</p>
              <p className="mt-1 flex flex-wrap items-center gap-3">
                <code className="text-xs break-all">{create.data.token}</code>
                <Copy key={create.data.id} text={create.data.token} label="Copy token" />
              </p>
            </div>
          )}
          {revoke.isError && <ErrorNote>{revoke.error.message}</ErrorNote>}
          {tokens.isError && <ErrorNote>{tokens.error.message}</ErrorNote>}
          {tokens.data?.length === 0 && <p className="text-slate-600">No active tokens.</p>}
          <ul aria-label="Active tokens" className="divide-y divide-slate-100">
            {tokens.data?.map((t) => (
              <li key={t.id} className="flex items-center justify-between gap-4 py-2">
                <div>
                  <p className="font-medium text-slate-900">
                    {t.name} <code className="text-xs text-slate-500">{t.prefix}…</code>
                  </p>
                  <p className="text-xs text-slate-500">
                    {t.last_used_at
                      ? `last used ${formatDateTimeIST(t.last_used_at)}`
                      : 'never used'}{' '}
                    · expires {formatDateTimeIST(t.expires_at)}
                  </p>
                </div>
                <button
                  type="button"
                  aria-label={`Revoke ${t.name}`}
                  onClick={() =>
                    revoke.mutate(t.id, {
                      onSuccess: () => {
                        if (create.data?.id === t.id) create.reset()
                      },
                    })
                  }
                  className="text-xs text-rose-700 hover:underline"
                >
                  Revoke
                </button>
              </li>
            ))}
          </ul>
        </div>
      </Card>
      <Card title="Set up the other app">
        <div className="space-y-6">
          <Config
            title="Over HTTP"
            hint="For apps that accept a web address, such as VS Code (.vscode/mcp.json). Mini-Aladdin must be running."
            text={httpConfig()}
          />
          <Config
            title="As a local program"
            hint="For apps that start MCP servers themselves, such as Claude Desktop (claude_desktop_config.json). Replace the folder with yours. The database must be running."
            text={localConfig}
          />
        </div>
      </Card>
    </div>
  )
}
