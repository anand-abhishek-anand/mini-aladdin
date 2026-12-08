import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { ApiError } from '../../api/client'
import { getLatestVar, getScenarios, listRiskRuns, runStress, runVar } from '../../api/risk'
import type {
  RiskReport,
  RiskRunSummary,
  ScenarioLibrary,
  StressReport,
  StressRequest,
  VaRRequest,
} from '../../types/api'

const key = (portfolioId: string, ...rest: string[]) => ['portfolios', portfolioId, 'risk', ...rest]

/** The last stored VaR run, or `null` when none has been run yet (a 404, not an error). */
export function useLatestVar(portfolioId: string) {
  return useQuery<RiskReport | null, ApiError>({
    queryKey: key(portfolioId, 'var', 'latest'),
    queryFn: async () => {
      try {
        return await getLatestVar(portfolioId)
      } catch (error) {
        if ((error as ApiError).code === 'NO_RISK_RUN') return null
        throw error
      }
    },
    retry: false,
  })
}

export function useRunVar(portfolioId: string) {
  const client = useQueryClient()
  return useMutation<RiskReport, ApiError, VaRRequest>({
    mutationFn: (body) => runVar(portfolioId, body),
    onSuccess: (report) => {
      client.setQueryData(key(portfolioId, 'var', 'latest'), report)
      void client.invalidateQueries({ queryKey: key(portfolioId, 'runs') })
    },
  })
}

export function useScenarios(portfolioId: string) {
  return useQuery<ScenarioLibrary, ApiError>({
    queryKey: key(portfolioId, 'scenarios'),
    queryFn: () => getScenarios(portfolioId),
    retry: false,
  })
}

export function useRunStress(portfolioId: string) {
  const client = useQueryClient()
  return useMutation<StressReport, ApiError, StressRequest>({
    mutationFn: (body) => runStress(portfolioId, body),
    onSuccess: () => void client.invalidateQueries({ queryKey: key(portfolioId, 'runs') }),
  })
}

export function useRiskRuns(portfolioId: string) {
  return useQuery<RiskRunSummary[], ApiError>({
    queryKey: key(portfolioId, 'runs'),
    queryFn: () => listRiskRuns(portfolioId),
    retry: false,
  })
}
