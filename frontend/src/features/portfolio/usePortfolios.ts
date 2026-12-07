import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { ApiError } from '../../api/client'
import {
  createPortfolio,
  createTransaction,
  getPortfolio,
  getSummary,
  listBenchmarks,
  listPortfolios,
  listTransactions,
  reconcile,
  reverseTransaction,
} from '../../api/portfolios'
import type {
  Benchmark,
  Portfolio,
  PortfolioSummary,
  ReconcileReport,
  Transaction,
  TransactionInput,
  TransactionPage,
  TransactionResult,
} from '../../types/api'

export function usePortfolios() {
  return useQuery<Portfolio[], ApiError>({
    queryKey: ['portfolios'],
    queryFn: listPortfolios,
  })
}

export function useBenchmarks() {
  return useQuery<Benchmark[], ApiError>({
    queryKey: ['market', 'benchmarks'],
    queryFn: listBenchmarks,
    staleTime: Infinity,
  })
}

export function useCreatePortfolio() {
  const client = useQueryClient()
  return useMutation<Portfolio, ApiError, Parameters<typeof createPortfolio>[0]>({
    mutationFn: (body) => createPortfolio(body), // v5 passes a 2nd context argument
    onSuccess: () => client.invalidateQueries({ queryKey: ['portfolios'] }),
  })
}

export function usePortfolio(id: string) {
  return useQuery<Portfolio, ApiError>({
    queryKey: ['portfolios', id],
    queryFn: () => getPortfolio(id),
  })
}

export function useSummary(id: string, priceSource?: string) {
  return useQuery<PortfolioSummary, ApiError>({
    queryKey: ['portfolios', id, 'summary', priceSource ?? 'default'],
    queryFn: () => getSummary(id, priceSource),
  })
}

export function useTransactions(id: string) {
  return useQuery<TransactionPage, ApiError>({
    queryKey: ['portfolios', id, 'transactions'],
    queryFn: () => listTransactions(id),
  })
}

export function useReconcile(id: string) {
  return useQuery<ReconcileReport, ApiError>({
    queryKey: ['portfolios', id, 'reconcile'],
    queryFn: () => reconcile(id),
  })
}

/** Any ledger change invalidates everything under ['portfolios', id]: summary, list, checks. */
function useLedgerMutation<TVars, TResult>(fn: (vars: TVars) => Promise<TResult>) {
  const client = useQueryClient()
  return useMutation<TResult, ApiError, TVars>({
    mutationFn: fn,
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ['portfolios'] })
    },
  })
}

export function useCreateTransaction(id: string) {
  return useLedgerMutation<TransactionInput, TransactionResult>((body) =>
    createTransaction(id, body),
  )
}

export function useReverseTransaction(id: string) {
  return useLedgerMutation<{ transactionId: string; reason: string }, Transaction>(
    ({ transactionId, reason }) => reverseTransaction(id, transactionId, reason),
  )
}
