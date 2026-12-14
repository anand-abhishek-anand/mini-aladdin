import { session } from '../auth/session'
import type { TokenResponse, User } from '../types/api'
import { apiClient, setRefresher } from './client'

export async function register(body: {
  email: string
  password: string
  full_name: string
}): Promise<User> {
  const { data } = await apiClient.post<User>('/auth/register', body, {
    skipAuthRefresh: true,
  })
  return data
}

export async function login(email: string, password: string): Promise<User> {
  const { data } = await apiClient.post<TokenResponse>(
    '/auth/login',
    { email, password },
    { skipAuthRefresh: true }, // a wrong password is a 401 too: do not try to refresh
  )
  session.signIn(data.user, data.access_token)
  return data.user
}

export async function changeName(fullName: string): Promise<void> {
  const { data } = await apiClient.patch<User>('/auth/me', { full_name: fullName })
  const token = session.accessToken()
  if (token) session.signIn(data, token) // the header shows the new name at once
}

/** The server ends every other session and gives this browser a new one. */
export async function changePassword(current: string, next: string): Promise<void> {
  const { data } = await apiClient.post<TokenResponse>('/auth/password', {
    current_password: current,
    new_password: next,
  })
  session.signIn(data.user, data.access_token)
}

export async function logoutEverywhere(): Promise<void> {
  await apiClient.post('/auth/logout-all')
  session.signOut()
}

let inFlight: Promise<boolean> | null = null

/**
 * Exchange the refresh cookie for a new access token. Returns false when not signed in.
 *
 * Single-flight: concurrent callers share one request. This is not just an optimisation.
 * The server rotates the cookie on every refresh and treats a *second* use of the old cookie
 * as theft (revoking the session). Two parallel refreshes - e.g. React StrictMode mounting
 * twice, or several 401s at once - would trip that alarm.
 */
export function refreshSession(): Promise<boolean> {
  inFlight ??= apiClient
    .post<TokenResponse>('/auth/refresh', undefined, { skipAuthRefresh: true })
    .then(({ data }) => {
      session.signIn(data.user, data.access_token)
      return true
    })
    .catch(() => {
      session.signOut()
      return false
    })
    .finally(() => {
      inFlight = null
    })
  return inFlight
}

setRefresher(refreshSession)

export async function logout(): Promise<void> {
  try {
    await apiClient.post('/auth/logout', undefined, { skipAuthRefresh: true })
  } finally {
    session.signOut() // even if the network call fails, forget the token locally
  }
}
