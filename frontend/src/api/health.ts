import type { LivenessResponse, ReadinessResponse } from '../types/api'
import { apiClient } from './client'

export async function getLiveness(): Promise<LivenessResponse> {
  const { data } = await apiClient.get<LivenessResponse>('/health/live')
  return data
}

export async function getReadiness(): Promise<ReadinessResponse> {
  // 503 "not ready" is a meaningful answer (the DB is down), not a transport failure.
  const { data } = await apiClient.get<ReadinessResponse>('/health/ready', {
    validateStatus: (status) => status === 200 || status === 503,
  })
  return data
}
