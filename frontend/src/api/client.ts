import axios, { AxiosError } from 'axios'

import type { ErrorEnvelope } from '../types/api'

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

apiClient.interceptors.response.use(
  (response) => response,
  (error: unknown) => Promise.reject(toApiError(error)),
)
