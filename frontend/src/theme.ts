import { useSyncExternalStore } from 'react'

export type Theme = 'system' | 'light' | 'dark'

/** Also read by the small script in index.html, which runs before the first paint. */
const KEY = 'theme'
const listeners = new Set<() => void>()

/** The saved choice. Without storage (private browsing) the choice follows the system. */
export function getTheme(): Theme {
  try {
    const saved = localStorage.getItem(KEY)
    return saved === 'light' || saved === 'dark' ? saved : 'system'
  } catch {
    return 'system'
  }
}

const systemIsDark = () => window.matchMedia?.('(prefers-color-scheme: dark)').matches ?? false

function apply() {
  const theme = getTheme()
  const dark = theme === 'dark' || (theme === 'system' && systemIsDark())
  document.documentElement.dataset.theme = dark ? 'dark' : 'light'
}

export function setTheme(theme: Theme) {
  try {
    localStorage.setItem(KEY, theme)
  } catch {
    // Not saved: nothing else can be done here.
  }
  apply()
  for (const listener of listeners) listener()
}

/** Follow the system while the choice is "system", and other tabs of this app. */
export function startTheme() {
  apply()
  window.matchMedia?.('(prefers-color-scheme: dark)').addEventListener('change', apply)
  window.addEventListener('storage', () => {
    apply()
    for (const listener of listeners) listener()
  })
}

export function useTheme(): Theme {
  return useSyncExternalStore((listener) => {
    listeners.add(listener)
    return () => listeners.delete(listener)
  }, getTheme)
}
