// Before the first paint, so a dark page does not flash white. Same rule as src/theme.ts.
// A file of its own, because the security policy allows no scripts inside the page.
try {
  const t = localStorage.getItem('theme')
  const dark = t === 'dark' || (t !== 'light' && matchMedia('(prefers-color-scheme: dark)').matches)
  document.documentElement.dataset.theme = dark ? 'dark' : 'light'
} catch {
  // No storage (a strict private mode): the light theme stays.
}
