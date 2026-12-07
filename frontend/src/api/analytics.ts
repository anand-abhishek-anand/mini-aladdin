import type { CorrelationReport, PerformanceReport } from '../types/api'
import { apiClient } from './client'

export interface PerformanceParams {
  start?: string
  end?: string
  riskFreeRate?: number
  priceSource?: string
}

export async function getPerformance(
  portfolioId: string,
  params: PerformanceParams = {},
): Promise<PerformanceReport> {
  const { data } = await apiClient.get<PerformanceReport>(
    `/portfolios/${portfolioId}/analytics/performance`,
    {
      params: {
        start: params.start,
        end: params.end,
        risk_free_rate: params.riskFreeRate,
        price_source: params.priceSource,
      },
    },
  )
  return data
}

export async function getCorrelation(portfolioId: string): Promise<CorrelationReport> {
  const { data } = await apiClient.get<CorrelationReport>(
    `/portfolios/${portfolioId}/analytics/correlation`,
  )
  return data
}
