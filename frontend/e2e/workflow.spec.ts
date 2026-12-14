import { readFile } from 'node:fs/promises'

import { expect, type Page, test } from '@playwright/test'

const EMAIL = 'workflow@example.com'
const PASSWORD = 'correct horse battery staple'
const NEW_PASSWORD = 'another long passphrase'
const START = '2024-01-02'

test.describe.configure({ mode: 'serial' }) // one story: each step uses what the last one made

let page: Page
let portfolioUrl = ''
const blocked: string[] = [] // what the Content-Security-Policy refused

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage()
  page.on('console', (m) => {
    if (/content security policy/i.test(m.text())) blocked.push(m.text())
  })
})
test.afterEach(() => expect(blocked).toEqual([]))
test.afterAll(() => page.close())

const region = (name: string | RegExp) => page.getByRole('region', { name })

async function record(type: string, fields: Record<string, string>) {
  const form = page.getByRole('form', { name: 'Record a transaction' })
  await form.getByLabel('Type').selectOption(type)
  await form.getByLabel('Trade date').fill(START)
  for (const [id, value] of Object.entries(fields)) await form.locator(`#txn-${id}`).fill(value)
  await form.getByRole('button', { name: 'Save transaction' }).click()
  return form
}

async function signIn(password: string) {
  await page.getByLabel('Email').fill(EMAIL)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
}

test('a visitor is sent to login, registers and lands on an empty dashboard', async () => {
  await page.goto('/')
  await expect(page).toHaveURL(/\/login$/)
  await page.getByRole('link', { name: 'Create an account' }).click()
  await page.getByLabel('Full name').fill('Work Flow')
  await page.getByLabel('Email').fill(EMAIL)
  await page.getByLabel('Password').fill('short')
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByRole('alert')).toContainText('at least 10 characters')
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()
  await expect(page.getByText('No portfolios yet.')).toBeVisible()
})

test('prices are fetched and marked as synthetic', async () => {
  for (const symbol of ['RELIANCE.NS', 'TCS.NS', '^NSEI']) {
    await page.goto(`/market/${encodeURIComponent(symbol)}`)
    await page.getByRole('button', { name: /^Sync from Demo/ }).click()
    await expect(page.getByText('Synthetic demo data.')).toBeVisible()
    await expect(region('Recent bars')).toBeVisible()
  }
})

test('a portfolio takes a deposit and two purchases, and refuses to overspend', async () => {
  await page.goto('/portfolios')
  await page.getByLabel('Name').fill('Story')
  await page.getByRole('button', { name: 'Create' }).click()
  await page.getByRole('link', { name: /Story/ }).click()
  await expect(page.getByRole('heading', { name: 'Story' })).toBeVisible()
  portfolioUrl = new URL(page.url()).pathname

  const form = await record('DEPOSIT', { amount: '1000000' })
  await expect(form.getByText(/Recorded deposit/)).toBeVisible()
  await record('BUY', { symbol: 'RELIANCE.NS', quantity: '100', price: '1000' })
  await expect(form.getByText(/Recorded buy RELIANCE.NS/)).toBeVisible()
  await record('BUY', { symbol: 'TCS.NS', quantity: '100', price: '1000' })
  await expect(form.getByText(/Recorded buy TCS.NS/)).toBeVisible()
  await record('BUY', { symbol: 'TCS.NS', quantity: '100000', price: '1000' })
  await expect(form.getByRole('alert')).toContainText(/cash/i)

  await expect(page.getByText('Ledger reconciled')).toBeVisible()
  await expect(page.getByText('₹8,00,000.00').first()).toBeVisible() // the cash that is left
  await expect(region('Transactions')).toContainText('3 entries')
})

test('performance, risk, stress test and optimisation run on that portfolio', async () => {
  await page.goto(`${portfolioUrl}/performance`)
  await expect(region('Growth vs benchmark')).toBeVisible()
  await expect(region('All metrics')).toContainText('Sharpe ratio')

  await page.goto(`${portfolioUrl}/risk`)
  await page.getByRole('button', { name: 'Run VaR analysis' }).click()
  await expect(region(/Where the risk comes from/)).toBeVisible()
  await page.getByRole('button', { name: 'Run stress tests' }).click()
  await expect(page.getByRole('button', { name: 'Run stress tests' })).toBeEnabled()
  await expect(page.getByText(/no probability attached/).first()).toBeVisible()

  await page.goto(`${portfolioUrl}/optimization`)
  await page.getByRole('button', { name: 'Compare weightings' }).click()
  await expect(region('Weightings compared')).toBeVisible()
})

test('the assistant answers with a figure from the risk engine', async () => {
  await page.goto('/assistant')
  await page.getByLabel('Your question').fill('How much could I lose in one day?')
  await page.getByRole('button', { name: 'Ask', exact: true }).click()
  await expect(page.getByText(/estimated one-day loss is ₹[\d,]+/)).toBeVisible()
})

test('the report downloads in three formats and the ledger as CSV', async () => {
  async function download(name: string | RegExp) {
    const [file] = await Promise.all([
      page.waitForEvent('download'),
      page.getByRole('button', { name }).click(),
    ])
    return { name: file.suggestedFilename(), bytes: await readFile(await file.path()) }
  }
  await page.goto(`${portfolioUrl}/report`)
  await expect(region('What is in it').getByRole('link', { name: /^Open/ })).toHaveCount(6)
  for (const [button, extension, start] of [
    [/^PDF/, '.pdf', '%PDF'],
    [/^Excel/, '.xlsx', 'PK'],
    [/^CSV files/, '.zip', 'PK'],
  ] as const) {
    const file = await download(button)
    expect(file.name).toMatch(/^story-report-\d{8}-\d{4}\./)
    expect(file.name.endsWith(extension)).toBe(true)
    expect(file.bytes.subarray(0, start.length).toString()).toBe(start)
    expect(file.bytes.length).toBeGreaterThan(5_000)
    await expect(page.getByText('✓ Downloaded.')).toBeVisible()
  }
  await page.goto(portfolioUrl)
  const ledger = await download('Download CSV')
  expect(ledger.bytes.toString().trim().split('\n')).toHaveLength(4) // header and 3 entries
})

test('the dashboard shows the same value as the portfolio page', async () => {
  const total = page.getByText('Total value', { exact: true }).locator('xpath=following-sibling::p')
  const value = await total.first().innerText()
  expect(value).toMatch(/^₹[\d,]+\.\d\d$/)
  await page.getByRole('link', { name: 'Dashboard' }).click()
  const card = region('Story')
  await expect(card.getByText(value)).toBeVisible()
  await expect(card.getByText('95% 1-day VaR')).toBeVisible()
  await expect(total.first()).toHaveText(value) // one portfolio: the combined value is the same
})

for (const theme of ['light', 'dark'] as const) {
  test(`no page is wider than a phone screen (${theme})`, async () => {
    await page.setViewportSize({ width: 375, height: 812 })
    await page.evaluate((t) => localStorage.setItem('theme', t), theme)
    const failures: string[] = []
    for (const path of [
      '/dashboard',
      '/portfolios',
      portfolioUrl,
      `${portfolioUrl}/performance`,
      `${portfolioUrl}/risk`,
      `${portfolioUrl}/optimization`,
      `${portfolioUrl}/report`,
      '/market',
      '/market/TCS.NS',
      '/predictions',
      '/assistant',
      '/assistant/documents',
      '/assistant/connect',
      '/settings',
      '/status',
    ]) {
      await page.goto(path)
      await page.waitForLoadState('networkidle')
      const width = () => page.evaluate(() => document.documentElement.scrollWidth)
      if ((await width()) > 375) failures.push(`${path}: ${await width()}px`)
      await page.screenshot({
        path: test
          .info()
          .outputPath(`${path.replace(portfolioUrl, '/p').replaceAll('/', '_')}.png`),
        fullPage: true,
      })
      // Every phone has its own font, and some are a good deal wider than the one on this computer.
      await page.addStyleTag({ content: '* { letter-spacing: 0.09em !important }' })
      if ((await width()) > 375) failures.push(`${path}, wide font: ${await width()}px`)
    }
    expect(failures).toEqual([])
    expect(await page.evaluate(() => document.documentElement.dataset.theme)).toBe(theme)
  })
}

test('the phone menu opens, navigates and closes', async () => {
  await page.goto('/dashboard')
  const link = page.getByRole('link', { name: 'Settings' })
  await expect(link).toBeHidden()
  await page.getByRole('button', { name: 'Menu' }).click()
  await link.click()
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible()
  await expect(link).toBeHidden()
  await page.setViewportSize({ width: 1280, height: 900 })
})

test('a changed password works, the old one does not, and others cannot see the portfolio', async ({
  browser,
}) => {
  await page.getByLabel('Current password').fill(PASSWORD)
  await page.getByLabel('New password', { exact: true }).fill(NEW_PASSWORD)
  await page.getByLabel('New password again').fill(NEW_PASSWORD)
  await page.getByRole('button', { name: 'Change password' }).click()
  await expect(page.getByText(/Password changed/)).toBeVisible()
  await page.reload() // the new refresh cookie brings the session back
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible()

  await page.getByRole('button', { name: 'Sign out', exact: true }).click()
  await signIn(PASSWORD)
  await expect(page.getByRole('alert')).toContainText('Invalid email or password')
  await signIn(NEW_PASSWORD)
  await expect(page.getByRole('button', { name: 'Sign out', exact: true })).toBeVisible()

  const stranger = await browser.newPage()
  await stranger.goto('/register')
  await stranger.getByLabel('Full name').fill('Some Body')
  await stranger.getByLabel('Email').fill('stranger@example.com')
  await stranger.getByLabel('Password').fill(PASSWORD)
  await stranger.getByRole('button', { name: 'Create account' }).click()
  await expect(stranger.getByText('No portfolios yet.')).toBeVisible()
  await stranger.goto(portfolioUrl)
  await expect(stranger.getByRole('alert')).toContainText('not found')
  await stranger.close()
})
