import type {
  ApiTokenCreated,
  ApiTokenInfo,
  AskRequest,
  AssistantStatus,
  Conversation,
  ConversationSummary,
  LibraryDocument,
} from '../types/api'
import { apiClient } from './client'

// One question is several model calls plus the calculations. nginx gives up after 120 s too.
const LONG = { timeout: 120_000 }

export async function getAssistantStatus(): Promise<AssistantStatus> {
  const { data } = await apiClient.get<AssistantStatus>('/assistant/status')
  return data
}

export async function ask(body: AskRequest): Promise<Conversation> {
  const { data } = await apiClient.post<Conversation>('/assistant/ask', body, LONG)
  return data
}

export async function listConversations(): Promise<ConversationSummary[]> {
  const { data } = await apiClient.get<ConversationSummary[]>('/assistant/conversations')
  return data
}

export async function getConversation(id: string): Promise<Conversation> {
  const { data } = await apiClient.get<Conversation>(`/assistant/conversations/${id}`)
  return data
}

export async function deleteConversation(id: string): Promise<void> {
  await apiClient.delete(`/assistant/conversations/${id}`)
}

export async function listDocuments(): Promise<LibraryDocument[]> {
  const { data } = await apiClient.get<LibraryDocument[]>('/assistant/documents')
  return data
}

export async function uploadDocument(file: File): Promise<LibraryDocument> {
  const form = new FormData()
  form.append('file', file)
  const { data } = await apiClient.post<LibraryDocument>('/assistant/documents', form, {
    timeout: 60_000,
    // Overrides the client's JSON default; the browser adds the boundary.
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return data
}

export async function deleteDocument(id: string): Promise<void> {
  await apiClient.delete(`/assistant/documents/${id}`)
}

export async function listTokens(): Promise<ApiTokenInfo[]> {
  const { data } = await apiClient.get<ApiTokenInfo[]>('/assistant/tokens')
  return data
}

export async function createToken(body: { name: string; days: number }): Promise<ApiTokenCreated> {
  const { data } = await apiClient.post<ApiTokenCreated>('/assistant/tokens', body)
  return data
}

export async function revokeToken(id: string): Promise<void> {
  await apiClient.delete(`/assistant/tokens/${id}`)
}
