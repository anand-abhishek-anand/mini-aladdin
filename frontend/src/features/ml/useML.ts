import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'

import type { ApiError } from '../../api/client'
import {
  getForecastExplanation,
  getJob,
  getMLModel,
  getMLTasks,
  getModelExplanation,
  getPredictions,
  listMLModels,
  trainModels,
} from '../../api/ml'
import type {
  JobAccepted,
  JobStatus,
  MLGlobalExplanation,
  MLLocalExplanation,
  MLModelDetail,
  MLModelSummary,
  MLTaskInfo,
  MLTaskKey,
  MLTaskPredictions,
} from '../../types/api'

const FINISHED = new Set(['SUCCESS', 'FAILURE', 'REVOKED'])

export function useMLTasks() {
  return useQuery<MLTaskInfo[], ApiError>({
    queryKey: ['ml', 'tasks'],
    queryFn: getMLTasks,
    staleTime: Infinity,
  })
}

export function usePredictions(task: MLTaskKey) {
  return useQuery<MLTaskPredictions, ApiError>({
    queryKey: ['ml', 'predictions', task],
    queryFn: () => getPredictions(task),
  })
}

export function useMLModel(id: string | undefined) {
  return useQuery<MLModelDetail, ApiError>({
    queryKey: ['ml', 'models', 'detail', id],
    queryFn: () => getMLModel(id ?? ''),
    enabled: Boolean(id),
  })
}

export function useMLModels(task: MLTaskKey) {
  return useQuery<MLModelSummary[], ApiError>({
    queryKey: ['ml', 'models', 'list', task],
    queryFn: () => listMLModels(task),
  })
}

export function useModelExplanation(id: string) {
  return useQuery<MLGlobalExplanation, ApiError>({
    queryKey: ['ml', 'models', 'explanation', id],
    queryFn: () => getModelExplanation(id),
  })
}

export function useForecastExplanation(task: MLTaskKey, symbol: string) {
  return useQuery<MLLocalExplanation, ApiError>({
    queryKey: ['ml', 'explanations', task, symbol],
    queryFn: () => getForecastExplanation(task, symbol),
  })
}

export function useTrainModels() {
  return useMutation<JobAccepted, ApiError, MLTaskKey[]>({ mutationFn: trainModels })
}

/** Polls a background job every 3 s until it finishes, then refreshes the ML queries. */
export function useJob(taskId: string | null) {
  const client = useQueryClient()
  const query = useQuery<JobStatus, ApiError>({
    queryKey: ['jobs', taskId],
    queryFn: () => getJob(taskId ?? ''),
    enabled: Boolean(taskId),
    refetchInterval: (q) => (q.state.data && FINISHED.has(q.state.data.state) ? false : 3000),
  })
  const done = query.data?.state === 'SUCCESS'
  useEffect(() => {
    if (done) void client.invalidateQueries({ queryKey: ['ml'] })
  }, [done, client])
  return query
}
