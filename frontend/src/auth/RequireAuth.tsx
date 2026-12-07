import { useEffect } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router'

import { refreshSession } from '../api/auth'
import { useSession } from './session'

/**
 * Route guard. On first load the in-memory token is empty, so try the refresh cookie once
 * before deciding the user is signed out (otherwise every page reload would log you out).
 */
export function RequireAuth() {
  const state = useSession()
  const location = useLocation()

  useEffect(() => {
    if (state.status === 'unknown') void refreshSession()
  }, [state.status])

  if (state.status === 'unknown') {
    return (
      <p className="animate-pulse text-sm text-slate-500" aria-live="polite">
        Restoring your session…
      </p>
    )
  }
  if (state.status === 'signed_out') {
    // Remember where the user was going, so login can send them back there.
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  }
  return <Outlet />
}

/** Try the refresh cookie once on public pages too, so the header knows who is signed in. */
export function useBootstrapSession() {
  const state = useSession()
  useEffect(() => {
    if (state.status === 'unknown') void refreshSession()
  }, [state.status])
  return state
}
