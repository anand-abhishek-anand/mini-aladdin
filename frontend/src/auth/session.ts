import { useSyncExternalStore } from 'react'

import type { User } from '../types/api'

/**
 * The signed-in session, held in memory only.
 *
 * Why not localStorage? Any script on the page can read localStorage, so one XSS bug would
 * leak the token. A variable in memory disappears on reload; the httpOnly refresh cookie
 * (which scripts cannot read) brings the session back via POST /auth/refresh.
 */
export type SessionState =
  | { status: 'unknown' } // app just loaded, refresh not tried yet
  | { status: 'signed_out' }
  | { status: 'signed_in'; user: User; accessToken: string }

let state: SessionState = { status: 'unknown' }
const listeners = new Set<() => void>()

function emit() {
  for (const listener of listeners) listener()
}

export const session = {
  get: (): SessionState => state,
  accessToken: (): string | null => (state.status === 'signed_in' ? state.accessToken : null),
  signIn(user: User, accessToken: string) {
    state = { status: 'signed_in', user, accessToken }
    emit()
  },
  signOut() {
    state = { status: 'signed_out' }
    emit()
  },
  /** Tests only: back to the just-loaded state. */
  reset() {
    state = { status: 'unknown' }
    emit()
  },
  subscribe(listener: () => void) {
    listeners.add(listener)
    return () => listeners.delete(listener)
  },
}

export function useSession(): SessionState {
  return useSyncExternalStore(session.subscribe, session.get)
}
