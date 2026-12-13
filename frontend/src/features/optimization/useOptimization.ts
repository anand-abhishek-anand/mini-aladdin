import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { ApiError } from '../../api/client'
import {
  getLatestOptimization,
  getOptimizationRun,
  getUniverse,
  listOptimizationRuns,
  runOptimization,
} from '../../api/optimization'
import type {
  OptimizationReport,
  OptimizationRequest,
  OptimizationRunSummary,
  OptimizationUniverse,
} from '../../types/api'

const key = (portfolioId: string, ...rest: string[]) => [
  'portfolios',
  portfolioId,
  'optimization',
  ...rest,
]

export function useUniverse(portfolioId: string) {
  return useQuery<OptimizationUniverse, ApiError>({
    queryKey: key(portfolioId, 'universe'),
    queryFn: () => getUniverse(portfolioId),
    retry: false,
  })
}

/** A stored run (`null` = the newest one). Resolves to `null` when nothing has been run yet. */
export function useOptimization(portfolioId: string, runGroup: string | null) {
  return useQuery<OptimizationReport | null, ApiError>({
    queryKey: key(portfolioId, 'report', runGroup ?? 'latest'),
    queryFn: async () => {
      if (runGroup) return getOptimizationRun(portfolioId, runGroup)
      try {
        return await getLatestOptimization(portfolioId)
      } catch (error) {
        if ((error as ApiError).code === 'NO_OPTIMIZATION') return null
        throw error
      }
    },
    retry: false,
  })
}

export function useOptimizationRuns(portfolioId: string) {
  return useQuery<OptimizationRunSummary[], ApiError>({
    queryKey: key(portfolioId, 'runs'),
    queryFn: () => listOptimizationRuns(portfolioId),
    retry: false,
  })
}

export function useRunOptimization(portfolioId: string) {
  const client = useQueryClient()
  return useMutation<OptimizationReport, ApiError, OptimizationRequest>({
    mutationFn: (body) => runOptimization(portfolioId, body),
    onSuccess: (report) => {
      client.setQueryData(key(portfolioId, 'report', 'latest'), report)
      void client.invalidateQueries({ queryKey: key(portfolioId, 'runs') })
    },
  })
}
