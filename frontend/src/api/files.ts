import { apiClient } from './client'

/**
 * Downloads go through the authenticated client (a plain link would not carry the token),
 * then are handed to the browser as a file.
 */
export async function downloadFile(
  url: string,
  params: Record<string, string>,
  fallbackName: string,
): Promise<void> {
  const response = await apiClient.get<Blob>(url, {
    params,
    responseType: 'blob',
    timeout: 60_000, // a long history takes a few seconds to draw
  })
  const disposition = String(response.headers['content-disposition'] ?? '')
  const link = document.createElement('a')
  link.href = URL.createObjectURL(response.data)
  link.download = /filename="([^"]+)"/.exec(disposition)?.[1] ?? fallbackName
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(link.href)
}
