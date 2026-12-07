import { keepPreviousData, useQuery } from '@tanstack/react-query'

import { getCorrelation, getPerformance, type PerformanceParams } from '../../api/analytics'
import type { ApiError } from '../../api/client'
import type { CorrelationReport, PerformanceReport } from '../../types/api'

// Keys start with ['portfolios', id]: every ledger change invalidates ['portfolios'],
// so analytics refetch after a new transaction without extra wiring.
export function usePerformance(portfolioId: string, params: PerformanceParams) {
  return useQuery<PerformanceReport, ApiError>({
    queryKey: ['portfolios', portfolioId, 'analytics', 'performance', params],
    queryFn: () => getPerformance(portfolioId, params),
    placeholderData: keepPreviousData, // keep the old chart while a new range loads
    retry: false,
  })
}

export function useCorrelation(portfolioId: string) {
  return useQuery<CorrelationReport, ApiError>({
    queryKey: ['portfolios', portfolioId, 'analytics', 'correlation'],
    queryFn: () => getCorrelation(portfolioId),
    retry: false,
  })
}
