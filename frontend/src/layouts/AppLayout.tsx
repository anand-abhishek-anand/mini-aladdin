import { useState } from 'react'
import { Link, NavLink, Outlet, useNavigate } from 'react-router'

import { logout } from '../api/auth'
import { useBootstrapSession } from '../auth/RequireAuth'

/**
 * Navigation lists only pages that exist and work. Each milestone adds its own entries,
 * so there are never links to unfinished screens.
 */
const NAV_ITEMS = [
  { to: '/dashboard', label: 'Dashboard', auth: true },
  { to: '/portfolios', label: 'Portfolios', auth: true },
  { to: '/market', label: 'Market data', auth: true },
  { to: '/predictions', label: 'Predictions', auth: true },
  { to: '/assistant', label: 'AI Assistant', auth: true },
  { to: '/settings', label: 'Settings', auth: true },
  { to: '/status', label: 'System status', auth: false },
] as const

function UserMenu() {
  const state = useBootstrapSession()
  const navigate = useNavigate()
  if (state.status === 'unknown') return null
  if (state.status === 'signed_out') {
    return (
      <Link
        to="/login"
        className="text-sm font-medium text-header-ink underline-offset-4 hover:underline"
      >
        Sign in
      </Link>
    )
  }
  return (
    <div className="flex items-center gap-3 text-sm">
      <span className="hidden text-header-muted sm:inline">
        {state.user.full_name}
        {state.user.role === 'ADMIN' && <span className="ml-1 text-xs">(admin)</span>}
      </span>
      <button
        type="button"
        onClick={() => void logout().then(() => navigate('/login'))}
        className="rounded-md px-2 py-1 font-medium whitespace-nowrap text-header-ink ring-1 ring-header-line hover:ring-header-muted"
      >
        Sign out
      </button>
    </div>
  )
}

export function AppLayout() {
  const state = useBootstrapSession()
  const [menuOpen, setMenuOpen] = useState(false) // phones only: wider screens always show it
  const items = NAV_ITEMS.filter((item) => !item.auth || state.status === 'signed_in')
  return (
    <div className="flex min-h-screen flex-col">
      <header className="border-b border-header-line bg-header text-header-ink">
        <div className="mx-auto flex max-w-7xl items-center gap-3 px-4 py-3 md:px-6">
          <button
            type="button"
            aria-expanded={menuOpen}
            aria-controls="main-menu"
            onClick={() => setMenuOpen(!menuOpen)}
            className="rounded-md px-2 py-1 text-sm font-medium ring-1 ring-header-line md:hidden"
          >
            Menu
          </button>
          <img src="/favicon.svg" alt="" className="hidden h-7 w-7 sm:block" />
          <Link to="/" className="text-lg font-semibold tracking-tight whitespace-nowrap">
            Mini-Aladdin
          </Link>
          <span className="ml-2 hidden text-xs text-header-muted lg:inline">
            Portfolio &amp; risk analytics · NSE / BSE
          </span>
          <div className="ml-auto">
            <UserMenu />
          </div>
        </div>
      </header>

      <div className="border-b border-amber-200 bg-amber-50 px-4 py-1.5 text-center text-xs text-amber-800">
        Educational prototype. Not investment advice. No real trades are executed.
      </div>

      <div className="mx-auto flex w-full max-w-7xl flex-1 flex-col gap-6 px-4 py-6 md:flex-row md:gap-8 md:px-6 md:py-8">
        <nav
          id="main-menu"
          aria-label="Main"
          className={`${menuOpen ? 'block' : 'hidden'} shrink-0 md:block md:w-44`}
        >
          <ul className="space-y-1">
            {items.map((item) => (
              <li key={item.to}>
                <NavLink
                  to={item.to}
                  onClick={() => setMenuOpen(false)}
                  className={({ isActive }) =>
                    `block rounded-lg px-3 py-2 text-sm font-medium transition ${
                      isActive
                        ? 'bg-surface text-slate-900 shadow-sm ring-1 ring-slate-200'
                        : 'text-slate-600 hover:bg-surface hover:text-slate-900'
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
