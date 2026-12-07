import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'

import type { ApiError } from '../../api/client'
import {
  getDataStatus,
  getPriceHistory,
  getProviders,
  searchInstruments,
  syncInstrument,
} from '../../api/market'
import type { DataStatus, PriceHistory, Provider, SyncRun } from '../../types/api'

/** Wait until the user pauses typing before searching (one request, not one per keystroke). */
export function useDebounced<T>(value: T, delayMs = 250): T {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs)
    return () => clearTimeout(timer)
  }, [value, delayMs])
  return debounced
}

export function useInstrumentSearch(query: string) {
  const q = useDebounced(query.trim())
  return useQuery({
    queryKey: ['instruments', 'search', q],
    queryFn: () => searchInstruments(q),
    placeholderData: keepPreviousData, // keep old results visible while the next ones load
  })
}

export function useProviders() {
  return useQuery<Provider[], ApiError>({
    queryKey: ['market', 'providers'],
    queryFn: getProviders,
    staleTime: Infinity,
  })
}

export function usePriceHistory(symbol: string, source: string | undefined, start?: string) {
  return useQuery<PriceHistory, ApiError>({
    queryKey: ['market', 'prices', symbol, source, start],
    queryFn: () => getPriceHistory(symbol, { source, start }),
    enabled: Boolean(source),
    placeholderData: keepPreviousData,
  })
}

export function useDataStatus(symbol: string, source: string | undefined) {
  return useQuery<DataStatus, ApiError>({
    queryKey: ['market', 'status', symbol, source],
    queryFn: () => getDataStatus(symbol, source),
    enabled: Boolean(source),
  })
}

export function useSyncInstrument(symbol: string) {
  const queryClient = useQueryClient()
  return useMutation<SyncRun, ApiError, string | undefined>({
    mutationFn: (provider) => syncInstrument(symbol, provider),
    // Success *or* failure changes what is stored/recorded: refresh everything market-related.
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['market'] }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['instruments'] }),
  })
}
