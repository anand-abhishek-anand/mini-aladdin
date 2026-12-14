import axios, { AxiosError, type InternalAxiosRequestConfig } from 'axios'

import { session } from '../auth/session'
import type { ErrorEnvelope } from '../types/api'

declare module 'axios' {
  interface AxiosRequestConfig {
    /** Auth endpoints themselves must not trigger a refresh-and-retry. */
    skipAuthRefresh?: boolean
    /** Set on the one retry after a refresh, so a request is never retried twice. */
    _retriedAfterRefresh?: boolean
  }
}

/**
 * One configured HTTP client for the whole app.
 * - baseURL `/api/v1` is proxied to FastAPI by Vite in development and by nginx in Docker.
 * - Every failure is converted into an `ApiError`, so components handle a single error shape.
 */
export const apiClient = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL ?? '/api/v1',
  timeout: 15_000,
  headers: { 'Content-Type': 'application/json' },
})

export class ApiError extends Error {
  readonly status: number | null
  readonly code: string
  readonly details: Record<string, unknown>
  readonly requestId: string | null

  constructor(args: {
    message: string
    status: number | null
    code: string
    details?: Record<string, unknown>
    requestId?: string | null
  }) {
    super(args.message)
    this.name = 'ApiError'
    this.status = args.status
    this.code = args.code
    this.details = args.details ?? {}
    this.requestId = args.requestId ?? null
  }
}

function isErrorEnvelope(data: unknown): data is ErrorEnvelope {
  return (
    typeof data === 'object' &&
    data !== null &&
    'error' in data &&
    typeof (data as ErrorEnvelope).error?.code === 'string'
  )
}

export function toApiError(error: unknown): ApiError {
  if (error instanceof ApiError) return error
  if (error instanceof AxiosError) {
    const { response } = error
    if (!response) {
      return new ApiError({
        message: 'Cannot reach the Mini-Aladdin API. Is the backend running?',
        status: null,
        code: 'NETWORK_ERROR',
      })
    }
    if (isErrorEnvelope(response.data)) {
      const { code, message, details, request_id } = response.data.error
      return new ApiError({
        message,
        status: response.status,
        code,
        details,
        requestId: request_id,
      })
    }
    return new ApiError({
      message: `Request failed with status ${response.status}`,
      status: response.status,
      code: 'HTTP_ERROR',
    })
  }
  return new ApiError({ message: 'Unexpected error', status: null, code: 'UNKNOWN' })
}

// Attach the in-memory access token to every request.
apiClient.interceptors.request.use((config) => {
  const token = session.accessToken()
  if (token) config.headers.set('Authorization', `Bearer ${token}`)
  return config
})

// The refresher lives in api/auth.ts (which imports this file); it registers itself here to
// avoid a circular import.
let refresher: (() => Promise<boolean>) | null = null
export function setRefresher(fn: () => Promise<boolean>) {
  refresher = fn
}

apiClient.interceptors.response.use(
  (response) => response,
  async (error: unknown) => {
    const config = error instanceof AxiosError ? (error.config as InternalAxiosRequestConfig) : null
    const expired = error instanceof AxiosError && error.response?.status === 401
    // An access token lives 15 minutes. When it expires mid-session, refresh once and
    // replay the request, so the user never sees the expiry.
    if (expired && config && !config.skipAuthRefresh && !config._retriedAfterRefresh && refresher) {
      if (await refresher()) {
        config._retriedAfterRefresh = true
        return apiClient.request(config)
      }
    }
    // A failed download carries its JSON error as a file: unpack it to show the real reason.
    if (error instanceof AxiosError && error.response?.data instanceof Blob) {
      try {
        error.response.data = JSON.parse(await error.response.data.text())
      } catch {
        // Not JSON: the status line is all there is.
      }
    }
    return Promise.reject(toApiError(error))
  },
)
