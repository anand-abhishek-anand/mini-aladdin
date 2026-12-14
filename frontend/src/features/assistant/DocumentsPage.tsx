import { useRef, useState } from 'react'

import { Card } from '../../components/Card'
import type { LibraryDocument } from '../../types/api'
import { formatDateTimeIST } from '../../utils/format'
import { ErrorNote } from './AssistantPage'
import { useDeleteDocument, useDocuments, useUploadDocument } from './useAssistant'

const MAX_MB = 5

const size = (bytes: number) =>
  bytes >= 1_048_576 ? `${(bytes / 1_048_576).toFixed(1)} MB` : `${Math.ceil(bytes / 1024)} KB`

const describe = (d: LibraryDocument) =>
  [
    d.pages !== null && `${d.pages} ${d.pages === 1 ? 'page' : 'pages'}`,
    `${d.chunk_count} ${d.chunk_count === 1 ? 'passage' : 'passages'}`,
    size(d.size_bytes),
  ]
    .filter(Boolean)
    .join(' · ')

export function DocumentsPage() {
  const documents = useDocuments()
  const upload = useUploadDocument()
  const remove = useDeleteDocument()
  const input = useRef<HTMLInputElement>(null)
  const [tooLarge, setTooLarge] = useState<string | null>(null)
  const [confirming, setConfirming] = useState<string | null>(null)
  const mine = documents.data?.filter((d) => !d.shared) ?? []
  const shared = documents.data?.filter((d) => d.shared) ?? []

  function choose(file: File | undefined) {
    upload.reset()
    setTooLarge(null)
    if (!file) return
    if (file.size > MAX_MB * 1_048_576) {
      setTooLarge(`${file.name} is ${size(file.size)}. The limit is ${MAX_MB} MB.`)
    } else {
      upload.mutate(file)
    }
    if (input.current) input.current.value = '' // lets the same file be chosen again
  }

  return (
    <div className="space-y-6">
      <Card title="Your files">
        <div className="space-y-4 text-sm">
          <label className="block text-slate-700">
            Add a PDF, text or Markdown file (up to {MAX_MB} MB)
            <input
              ref={input}
              type="file"
              accept=".pdf,.txt,.md"
              disabled={upload.isPending}
              onChange={(event) => choose(event.target.files?.[0])}
              className="mt-2 block w-full text-sm file:mr-3 file:rounded-md file:border-0 file:bg-brand-600 file:px-3 file:py-1.5 file:text-on-ink"
            />
          </label>
          <p className="max-w-3xl text-xs text-slate-500">
            Files are stored and searched in this app, and only you can find them. When a question
            matches a file, the matching passages are sent to Google Gemini to write the answer. Do
            not upload anything confidential.
          </p>
          {upload.isPending && (
            <p role="status" className="text-slate-500">
              Reading the file…
            </p>
          )}
          {tooLarge && <ErrorNote>{tooLarge}</ErrorNote>}
          {upload.isError && <ErrorNote>{upload.error.message}</ErrorNote>}
          {remove.isError && <ErrorNote>{remove.error.message}</ErrorNote>}
          {documents.isError && <ErrorNote>{documents.error.message}</ErrorNote>}
          {documents.isPending && <p className="text-slate-500">Loading…</p>}
          {documents.data && mine.length === 0 && (
            <p className="text-slate-600">You have not added any files.</p>
          )}
          <ul aria-label="Your files" className="divide-y divide-slate-100">
            {mine.map((d) => (
              <li key={d.id} className="flex items-center justify-between gap-4 py-2">
                <div className="min-w-0">
                  <p className="truncate font-medium text-slate-900">{d.title}</p>
                  <p className="text-xs text-slate-500">
                    {describe(d)} · added {formatDateTimeIST(d.created_at)}
                  </p>
                </div>
                {confirming === d.id ? (
                  <button
                    type="button"
                    onClick={() => remove.mutate(d.id, { onSuccess: () => setConfirming(null) })}
                    className="shrink-0 text-xs font-medium text-rose-700 hover:underline"
                  >
                    Delete for good?
                  </button>
                ) : (
                  <button
                    type="button"
                    aria-label={`Delete ${d.title}`}
                    onClick={() => setConfirming(d.id)}
                    className="shrink-0 text-xs text-slate-600 hover:underline"
                  >
                    Delete
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
      </Card>
      <Card title="Course notes">
        <p className="text-xs text-slate-500">
          The teaching notes written for this project. Everyone can search them.
        </p>
        {documents.data && shared.length === 0 && (
          <p className="mt-2 text-sm text-slate-600">
            No notes are loaded. Run <code>python -m app.cli load-notes</code> in the backend.
          </p>
        )}
        <ul className="mt-3 grid gap-x-8 gap-y-1 text-sm text-slate-700 sm:grid-cols-2">
          {shared.map((d) => (
            <li key={d.id}>{d.title}</li>
          ))}
        </ul>
      </Card>
    </div>
  )
}
