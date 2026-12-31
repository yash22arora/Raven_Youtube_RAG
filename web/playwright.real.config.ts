import { defineConfig, devices } from '@playwright/test'

// Walks the UI against the real API (VITE_MOCK=0). Not part of the default test run.
export default defineConfig({
  testDir: './e2e',
  testMatch: /real\.spec\.ts/,
  timeout: 90_000,
  use: { baseURL: 'http://localhost:5173' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    command: 'pnpm exec vite --port 5173 --strictPort',
    url: 'http://localhost:5173',
    reuseExistingServer: false,
    env: { VITE_MOCK: '0' },
  },
})
