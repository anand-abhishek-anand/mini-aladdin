import type {
  OptimizationReport,
  OptimizationRequest,
  OptimizationRunSummary,
  OptimizationUniverse,
} from '../types/api'
import { apiClient } from './client'

// The walk-forward test re-optimises every quarter: allow a large stock list some time.
const LONG = { timeout: 60_000 }

const base = (portfolioId: string) => `/portfolios/${portfolioId}/optimization`

export async function getUniverse(portfolioId: string): Promise<OptimizationUniverse> {
  const { data } = await apiClient.get<OptimizationUniverse>(`${base(portfolioId)}/universe`)
  return data
}

export async function runOptimization(
  portfolioId: string,
  body: OptimizationRequest,
): Promise<OptimizationReport> {
  const { data } = await apiClient.post<OptimizationReport>(base(portfolioId), body, LONG)
  return data
}

export async function getLatestOptimization(portfolioId: string): Promise<OptimizationReport> {
  const { data } = await apiClient.get<OptimizationReport>(`${base(portfolioId)}/latest`)
  return data
}

export async function getOptimizationRun(
  portfolioId: string,
  runGroup: string,
): Promise<OptimizationReport> {
  const { data } = await apiClient.get<OptimizationReport>(`${base(portfolioId)}/runs/${runGroup}`)
  return data
}

export async function listOptimizationRuns(portfolioId: string): Promise<OptimizationRunSummary[]> {
  const { data } = await apiClient.get<OptimizationRunSummary[]>(`${base(portfolioId)}/runs`)
  return data
}
