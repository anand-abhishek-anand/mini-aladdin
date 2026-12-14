import { existsSync } from 'node:fs'
import { join } from 'node:path'

import { defineConfig } from '@playwright/test'

/**
 * Browser tests of the whole app: `npm run e2e`. They need PostgreSQL (docker compose up -d db)
 * and an installed Chromium or Chrome; nothing is downloaded. Set CHROMIUM_PATH if it is elsewhere.
 */
const installed = join(process.env.LOCALAPPDATA ?? '', 'Chromium', 'Application', 'chrome.exe')
const executablePath = process.env.CHROMIUM_PATH ?? (existsSync(installed) ? installed : undefined)

const python = process.platform === 'win32' ? '.venv\\Scripts\\python.exe' : '.venv/bin/python'

export default defineConfig({
  testDir: 'e2e',
  outputDir: 'test-results',
  timeout: 180_000,
  expect: { timeout: 20_000 }, // the first optimisation or PDF on a busy laptop is slow
  workers: 1, // one database, one story
  // On GitHub a failure is also written on the run's page, readable without downloading the log.
  reporter: process.env.GITHUB_ACTIONS ? [['list'], ['github']] : [['list']],
  use: {
    baseURL: 'http://127.0.0.1:4174',
    viewport: { width: 1280, height: 900 },
    locale: 'en-IN',
    timezoneId: 'Asia/Kolkata',
    colorScheme: 'light',
    trace: 'retain-on-failure',
    launchOptions: { executablePath },
  },
  webServer: [
    { command: 'node e2e/gemini-stand-in.mjs', url: 'http://127.0.0.1:8011' },
    {
      command: `${python} -m tests.e2e_server`,
      cwd: '../backend',
      url: 'http://127.0.0.1:8010/api/v1/health/ready',
      timeout: 180_000,
      stdout: 'pipe',
    },
    {
      // The production build, as the Docker image serves it.
      command: 'npx vite build && npx vite preview --host 127.0.0.1 --port 4174 --strictPort',
      url: 'http://127.0.0.1:4174',
      env: { API_TARGET: 'http://127.0.0.1:8010' },
      timeout: 180_000,
    },
  ],
})
