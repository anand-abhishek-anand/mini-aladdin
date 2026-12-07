import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'

import { session } from '../auth/session'
import { routes } from '../router'
import type { User } from '../types/api'

export const TEST_USER: User = {
  id: '00000000-0000-0000-0000-000000000001',
  email: 'asha@example.com',
  full_name: 'Asha Rao',
  role: 'USER',
  created_at: '2026-12-01T00:00:00Z',
  last_login_at: null,
}

/**
 * Render the real route tree in memory with a fresh, non-retrying query cache.
 * `signedIn` (default true) starts with a session, as if the user had just logged in;
 * pass false to start signed out (the app then tries the refresh cookie, which tests mock).
 */
export function renderRoute(path = '/', { signedIn = true }: { signedIn?: boolean } = {}) {
  if (signedIn) session.signIn(TEST_USER, 'test-access-token')
  else session.signOut()
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, refetchInterval: false } },
  })
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  const view = render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  return { ...view, router }
}
