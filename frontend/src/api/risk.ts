import type {
  RiskReport,
  RiskRunSummary,
  ScenarioLibrary,
  StressReport,
  StressRequest,
  VaRRequest,
} from '../types/api'
import { apiClient } from './client'
import { downloadFile } from './files'

// Simulations and a multi-scenario stress run can take a few seconds on a large portfolio.
const LONG = { timeout: 60_000 }

const base = (portfolioId: string) => `/portfolios/${portfolioId}/risk`

export async function runVar(portfolioId: string, body: VaRRequest): Promise<RiskReport> {
  const { data } = await apiClient.post<RiskReport>(`${base(portfolioId)}/var`, body, LONG)
  return data
}

export async function getLatestVar(portfolioId: string): Promise<RiskReport> {
  const { data } = await apiClient.get<RiskReport>(`${base(portfolioId)}/var/latest`)
  return data
}

export async function getScenarios(portfolioId: string): Promise<ScenarioLibrary> {
  const { data } = await apiClient.get<ScenarioLibrary>(`${base(portfolioId)}/scenarios`)
  return data
}

export async function runStress(portfolioId: string, body: StressRequest): Promise<StressReport> {
  const { data } = await apiClient.post<StressReport>(`${base(portfolioId)}/stress`, body, LONG)
  return data
}

export async function listRiskRuns(portfolioId: string): Promise<RiskRunSummary[]> {
  const { data } = await apiClient.get<RiskRunSummary[]>(`${base(portfolioId)}/runs`)
  return data
}

export const downloadRiskRun = (portfolioId: string, runId: string, format: 'csv' | 'json') =>
  downloadFile(`${base(portfolioId)}/runs/${runId}/export`, { format }, `risk-run.${format}`)
