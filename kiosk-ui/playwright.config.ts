import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  timeout: 30_000,
  fullyParallel: true,
  reporter: 'list',
  use: {
    baseURL: 'http://localhost:4180',
    viewport: { width: 1024, height: 600 },
    hasTouch: true,
    browserName: 'chromium',
  },
  webServer: { command: 'npm run preview', url: 'http://localhost:4180', reuseExistingServer: false, timeout: 60_000 },
})
