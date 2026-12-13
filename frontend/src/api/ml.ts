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
} from '../types/api'
import { apiClient } from './client'

export async function getMLTasks(): Promise<MLTaskInfo[]> {
  const { data } = await apiClient.get<MLTaskInfo[]>('/ml/tasks')
  return data
}

export async function listMLModels(task?: MLTaskKey): Promise<MLModelSummary[]> {
  const { data } = await apiClient.get<MLModelSummary[]>('/ml/models', { params: { task } })
  return data
}

export async function getMLModel(id: string): Promise<MLModelDetail> {
  const { data } = await apiClient.get<MLModelDetail>(`/ml/models/${id}`)
  return data
}

export async function getPredictions(task: MLTaskKey): Promise<MLTaskPredictions> {
  const { data } = await apiClient.get<MLTaskPredictions>(`/ml/predictions/${task}`)
  return data
}

export async function getModelExplanation(id: string): Promise<MLGlobalExplanation> {
  const { data } = await apiClient.get<MLGlobalExplanation>(`/ml/models/${id}/explanation`)
  return data
}

export async function getForecastExplanation(
  task: MLTaskKey,
  symbol: string,
): Promise<MLLocalExplanation> {
  const { data } = await apiClient.get<MLLocalExplanation>(
    `/ml/explanations/${task}/${encodeURIComponent(symbol)}`,
  )
  return data
}

/** Admin only. Training runs in the background worker; poll the job for its state. */
export async function trainModels(tasks: MLTaskKey[]): Promise<JobAccepted> {
  const { data } = await apiClient.post<JobAccepted>('/ml/train', { tasks })
  return data
}

export async function getJob(taskId: string): Promise<JobStatus> {
  const { data } = await apiClient.get<JobStatus>(`/market-data/jobs/${taskId}`)
  return data
}
