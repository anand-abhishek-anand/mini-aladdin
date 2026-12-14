/// <reference types="vitest/config" />
import { readFileSync } from 'node:fs'

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// `vite preview` (the browser tests) sends the same policy as nginx, so a page that breaks it fails.
const policy = /Content-Security-Policy "([^"]+)"/.exec(
  readFileSync(new URL('./nginx.conf', import.meta.url), 'utf8'),
)?.[1]
if (!policy) throw new Error('nginx.conf has no Content-Security-Policy')

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    // In development the browser talks to Vite (port 5173), which forwards /api to FastAPI.
    // Same origin in the browser means no CORS round-trips during development.
    proxy: {
      '/api': { target: process.env.API_TARGET ?? 'http://127.0.0.1:8000', changeOrigin: true },
    },
  },
  preview: { headers: { 'Content-Security-Policy': policy } },
  test: {
    include: ['src/**/*.test.{ts,tsx}'], // e2e/ belongs to Playwright
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    css: false,
    hookTimeout: 60_000, // page modules are imported in beforeAll; charts load slowly on a busy machine
  },
})
