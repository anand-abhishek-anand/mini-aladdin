import type { Dashboard, ReportContents } from '../types/api'
import { apiClient } from './client'
import { downloadFile } from './files'

export type ReportFormat = 'pdf' | 'xlsx' | 'csv'

export async function getDashboard(): Promise<Dashboard> {
  const { data } = await apiClient.get<Dashboard>('/dashboard', { timeout: 60_000 })
  return data
}

export async function getReportContents(portfolioId: string): Promise<ReportContents> {
  const { data } = await apiClient.get<ReportContents>(`/portfolios/${portfolioId}/report/contents`)
  return data
}

export const downloadReport = (portfolioId: string, format: ReportFormat) =>
  downloadFile(
    `/portfolios/${portfolioId}/report`,
    { format },
    `report.${format === 'csv' ? 'zip' : format}`,
  )

export const downloadLedger = (portfolioId: string) =>
  downloadFile(`/portfolios/${portfolioId}/transactions/export`, {}, 'transactions.csv')
