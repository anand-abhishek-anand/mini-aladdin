import type {
  Benchmark,
  Portfolio,
  PortfolioSummary,
  ReconcileReport,
  Transaction,
  TransactionInput,
  TransactionPage,
  TransactionResult,
} from '../types/api'
import { apiClient } from './client'

const base = (id: string) => `/portfolios/${id}`

export async function listPortfolios(): Promise<Portfolio[]> {
  const { data } = await apiClient.get<Portfolio[]>('/portfolios')
  return data
}

export async function createPortfolio(body: {
  name: string
  description?: string
  benchmark_code?: string | null
}): Promise<Portfolio> {
  const { data } = await apiClient.post<Portfolio>('/portfolios', body)
  return data
}

export async function getPortfolio(id: string): Promise<Portfolio> {
  const { data } = await apiClient.get<Portfolio>(base(id))
  return data
}

export async function archivePortfolio(id: string): Promise<Portfolio> {
  const { data } = await apiClient.post<Portfolio>(`${base(id)}/archive`)
  return data
}

export async function getSummary(id: string, priceSource?: string): Promise<PortfolioSummary> {
  const { data } = await apiClient.get<PortfolioSummary>(`${base(id)}/summary`, {
    params: { price_source: priceSource },
  })
  return data
}

export async function listTransactions(id: string, limit = 200): Promise<TransactionPage> {
  const { data } = await apiClient.get<TransactionPage>(`${base(id)}/transactions`, {
    params: { limit },
  })
  return data
}

export async function createTransaction(
  id: string,
  body: TransactionInput,
): Promise<TransactionResult> {
  const { data } = await apiClient.post<TransactionResult>(`${base(id)}/transactions`, body)
  return data
}

export async function reverseTransaction(
  id: string,
  transactionId: string,
  reason: string,
): Promise<Transaction> {
  const { data } = await apiClient.post<Transaction>(
    `${base(id)}/transactions/${transactionId}/reverse`,
    { reason },
  )
  return data
}

export async function reconcile(id: string): Promise<ReconcileReport> {
  const { data } = await apiClient.get<ReconcileReport>(`${base(id)}/reconcile`)
  return data
}

export async function listBenchmarks(): Promise<Benchmark[]> {
  const { data } = await apiClient.get<Benchmark[]>('/market-data/benchmarks')
  return data
}
