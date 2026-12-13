import { Link, NavLink, Outlet, useNavigate } from 'react-router'

import { logout } from '../api/auth'
import { useBootstrapSession } from '../auth/RequireAuth'

/**
 * Navigation lists only pages that exist and work. Each milestone adds its own entries,
 * so there are never links to unfinished screens.
 */
const NAV_ITEMS = [
  { to: '/portfolios', label: 'Portfolios', end: false, auth: true },
  { to: '/market', label: 'Market data', end: false, auth: true },
  { to: '/predictions', label: 'Predictions', end: false, auth: true },
  { to: '/assistant', label: 'AI Assistant', end: false, auth: true },
  { to: '/', label: 'System status', end: true, auth: false },
] as const

function UserMenu() {
  const state = useBootstrapSession()
  const navigate = useNavigate()
  if (state.status === 'unknown') return null
  if (state.status === 'signed_out') {
    return (
      <Link to="/login" className="text-sm font-medium text-slate-200 hover:text-white">
        Sign in
      </Link>
    )
  }
  return (
    <div className="flex items-center gap-3 text-sm">
      <span className="hidden text-slate-300 sm:inline">
        {state.user.full_name}
        {state.user.role === 'ADMIN' && (
          <span className="ml-1 text-xs text-amber-300">(admin)</span>
        )}
      </span>
      <button
        type="button"
        onClick={() => void logout().then(() => navigate('/login'))}
        className="rounded-md px-2 py-1 font-medium text-slate-200 ring-1 ring-slate-600 hover:text-white"
      >
        Sign out
      </button>
    </div>
  )
}

export function AppLayout() {
  const state = useBootstrapSession()
  const items = NAV_ITEMS.filter((item) => !item.auth || state.status === 'signed_in')
  return (
    <div className="flex min-h-screen flex-col">
      <header className="border-b border-slate-800 bg-slate-900 text-white">
        <div className="mx-auto flex max-w-7xl items-center gap-3 px-6 py-3">
          <img src="/favicon.svg" alt="" className="h-7 w-7" />
          <span className="text-lg font-semibold tracking-tight">Mini-Aladdin</span>
          <span className="ml-2 hidden text-xs text-slate-400 sm:inline">
            Portfolio &amp; risk analytics · NSE / BSE
          </span>
          <div className="ml-auto">
            <UserMenu />
          </div>
        </div>
      </header>

      <div className="border-b border-amber-200 bg-amber-50 px-6 py-1.5 text-center text-xs text-amber-800">
        Educational prototype. Not investment advice. No real trades are executed.
      </div>

      <div className="mx-auto flex w-full max-w-7xl flex-1 gap-8 px-6 py-8">
        <nav aria-label="Main" className="w-48 shrink-0">
          <ul className="space-y-1">
            {items.map((item) => (
              <li key={item.to}>
                <NavLink
                  to={item.to}
                  end={item.end}
                  className={({ isActive }) =>
                    `block rounded-lg px-3 py-2 text-sm font-medium transition ${
                      isActive
                        ? 'bg-white text-slate-900 shadow-sm ring-1 ring-slate-200'
                        : 'text-slate-600 hover:bg-white hover:text-slate-900'
                    }`
                  }
                >
                  {item.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
        <main className="min-w-0 flex-1">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
