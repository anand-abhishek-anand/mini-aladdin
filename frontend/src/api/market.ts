import type {
  DataStatus,
  Instrument,
  InstrumentSearchResponse,
  PriceHistory,
  Provider,
  SyncRun,
} from '../types/api'
import { apiClient } from './client'

/** Symbols contain ^ and & (e.g. ^NSEI, M&M.NS), so they must be URL-encoded in paths. */
const path = (symbol: string) => `/instruments/${encodeURIComponent(symbol)}`

export async function searchInstruments(q: string, limit = 100): Promise<InstrumentSearchResponse> {
  const { data } = await apiClient.get<InstrumentSearchResponse>('/instruments', {
    params: { q: q || undefined, limit },
  })
  return data
}

export async function getInstrument(symbol: string): Promise<Instrument> {
  const { data } = await apiClient.get<Instrument>(path(symbol))
  return data
}

export async function getPriceHistory(
  symbol: string,
  params: { source?: string; start?: string },
): Promise<PriceHistory> {
  const { data } = await apiClient.get<PriceHistory>(`${path(symbol)}/prices`, { params })
  return data
}

export async function getDataStatus(symbol: string, source?: string): Promise<DataStatus> {
  const { data } = await apiClient.get<DataStatus>(`${path(symbol)}/data-status`, {
    params: { source },
  })
  return data
}

export async function syncInstrument(symbol: string, provider?: string): Promise<SyncRun> {
  // A full first sync fetches ~5 years from the provider; allow longer than the default.
  const { data } = await apiClient.post<SyncRun>(
    `${path(symbol)}/sync`,
    { provider },
    { timeout: 120_000 },
  )
  return data
}

export async function getProviders(): Promise<Provider[]> {
  const { data } = await apiClient.get<Provider[]>('/market-data/providers')
  return data
}
