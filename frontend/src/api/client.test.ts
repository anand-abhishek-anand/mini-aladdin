import { AxiosError, AxiosHeaders, type AxiosResponse } from 'axios'
import { describe, expect, it } from 'vitest'

import { ApiError, toApiError } from './client'

function axiosErrorWith(status: number, data: unknown): AxiosError {
  const config = { headers: new AxiosHeaders() }
  const response = { status, data, statusText: '', headers: {}, config } as AxiosResponse
  return new AxiosError('failed', 'ERR_BAD_RESPONSE', config, null, response)
}

describe('toApiError', () => {
  it('unpacks the backend error envelope', () => {
    const error = toApiError(
      axiosErrorWith(422, {
        error: {
          code: 'INSUFFICIENT_DATA',
          message: 'Need at least 60 observations',
          details: { available: 12 },
          request_id: 'abc12345',
        },
      }),
    )
    expect(error).toBeInstanceOf(ApiError)
    expect(error.status).toBe(422)
    expect(error.code).toBe('INSUFFICIENT_DATA')
    expect(error.message).toBe('Need at least 60 observations')
    expect(error.details).toEqual({ available: 12 })
    expect(error.requestId).toBe('abc12345')
  })

  it('reports a network error when there is no response', () => {
    const error = toApiError(new AxiosError('Network Error', 'ERR_NETWORK'))
    expect(error.code).toBe('NETWORK_ERROR')
    expect(error.status).toBeNull()
    expect(error.message).toMatch(/backend running/)
  })

  it('handles non-envelope error bodies', () => {
    const error = toApiError(axiosErrorWith(502, '<html>Bad gateway</html>'))
    expect(error.code).toBe('HTTP_ERROR')
    expect(error.status).toBe(502)
  })

  it('handles unknown thrown values', () => {
    expect(toApiError('boom').code).toBe('UNKNOWN')
  })
})
