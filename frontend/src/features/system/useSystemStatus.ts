import { useQuery } from '@tanstack/react-query'

import { getLiveness, getReadiness } from '../../api/health'
import type { ApiError } from '../../api/client'

const REFRESH_MS = 30_000

/**
 * TanStack Query owns the server state: caching, background refresh every 30 s,
 * de-duplication of identical requests, and loading/error flags for the UI.
 */
export function useLiveness() {
  return useQuery<Awaited<ReturnType<typeof getLiveness>>, ApiError>({
    queryKey: ['health', 'live'],
    queryFn: getLiveness,
    refetchInterval: REFRESH_MS,
  })
}

export function useReadiness() {
  return useQuery<Awaited<ReturnType<typeof getReadiness>>, ApiError>({
    queryKey: ['health', 'ready'],
    queryFn: getReadiness,
    refetchInterval: REFRESH_MS,
  })
}
