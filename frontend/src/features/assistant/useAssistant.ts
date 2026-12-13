import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import * as api from '../../api/assistant'
import type { ApiError } from '../../api/client'
import type {
  ApiTokenCreated,
  ApiTokenInfo,
  AskRequest,
  AssistantStatus,
  Conversation,
  ConversationSummary,
  LibraryDocument,
} from '../../types/api'

const key = (...rest: string[]) => ['assistant', ...rest]

export function useAssistantStatus() {
  return useQuery<AssistantStatus, ApiError>({
    queryKey: key('status'),
    queryFn: api.getAssistantStatus,
  })
}

export function useConversations() {
  return useQuery<ConversationSummary[], ApiError>({
    queryKey: key('conversations'),
    queryFn: api.listConversations,
  })
}

export function useConversation(id: string | null) {
  return useQuery<Conversation, ApiError>({
    queryKey: key('conversation', id ?? ''),
    queryFn: () => api.getConversation(id ?? ''),
    enabled: id !== null,
    retry: false,
  })
}

export function useAsk() {
  const client = useQueryClient()
  return useMutation<Conversation, ApiError, AskRequest>({
    mutationFn: api.ask,
    onSuccess: (conversation) => {
      client.setQueryData(key('conversation', conversation.id), conversation)
      void client.invalidateQueries({ queryKey: key('conversations') })
      // Calculations the assistant ran are stored: other pages should show them.
      void client.invalidateQueries({ queryKey: ['portfolios'] })
    },
  })
}

export function useDeleteConversation() {
  const client = useQueryClient()
  return useMutation<void, ApiError, string>({
    mutationFn: api.deleteConversation,
    onSuccess: (_, id) => {
      client.removeQueries({ queryKey: key('conversation', id) })
      void client.invalidateQueries({ queryKey: key('conversations') })
    },
  })
}

export function useDocuments() {
  return useQuery<LibraryDocument[], ApiError>({
    queryKey: key('documents'),
    queryFn: api.listDocuments,
  })
}

export function useUploadDocument() {
  const client = useQueryClient()
  return useMutation<LibraryDocument, ApiError, File>({
    mutationFn: api.uploadDocument,
    onSuccess: () => client.invalidateQueries({ queryKey: key('documents') }),
  })
}

export function useDeleteDocument() {
  const client = useQueryClient()
  return useMutation<void, ApiError, string>({
    mutationFn: api.deleteDocument,
    onSuccess: () => client.invalidateQueries({ queryKey: key('documents') }),
  })
}

export function useTokens() {
  return useQuery<ApiTokenInfo[], ApiError>({ queryKey: key('tokens'), queryFn: api.listTokens })
}

export function useCreateToken() {
  const client = useQueryClient()
  return useMutation<ApiTokenCreated, ApiError, { name: string; days: number }>({
    mutationFn: api.createToken,
    onSuccess: () => client.invalidateQueries({ queryKey: key('tokens') }),
  })
}

export function useRevokeToken() {
  const client = useQueryClient()
  return useMutation<void, ApiError, string>({
    mutationFn: api.revokeToken,
    onSuccess: () => client.invalidateQueries({ queryKey: key('tokens') }),
  })
}
