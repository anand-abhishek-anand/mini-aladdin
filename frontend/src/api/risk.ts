import type {
  RiskReport,
  RiskRunSummary,
  ScenarioLibrary,
  StressReport,
  StressRequest,
  VaRRequest,
} from '../types/api'
import { apiClient } from './client'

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

/**
 * Downloads go through the authenticated client (a plain link would not carry the token),
 * then are handed to the browser as a file.
 */
export async function downloadRiskRun(
  portfolioId: string,
  runId: string,
  format: 'csv' | 'json',
): Promise<void> {
  const response = await apiClient.get<Blob>(`${base(portfolioId)}/runs/${runId}/export`, {
    params: { format },
    responseType: 'blob',
  })
  const disposition = String(response.headers['content-disposition'] ?? '')
  const filename = /filename="([^"]+)"/.exec(disposition)?.[1] ?? `risk-run.${format}`
  const url = URL.createObjectURL(response.data)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}
