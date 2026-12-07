/** Types mirroring the backend's Pydantic schemas (app/schemas). Keep them in sync. */

export interface LivenessResponse {
  status: 'ok'
  app: string
  version: string
  environment: string
}

export interface DatabaseStatus {
  status: 'up' | 'down'
  latency_ms: number | null
  migration_revision: string | null
  error: string | null
}

export interface ReadinessResponse {
  status: 'ready' | 'not_ready'
  database: DatabaseStatus
}

/** The error envelope every backend error uses (app/core/errors.py). */
export interface ErrorEnvelope {
  error: {
    code: string
    message: string
    details: Record<string, unknown>
    request_id: string
  }
}
