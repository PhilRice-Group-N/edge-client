import { defineConfig } from '@playwright/test'

/**
 * Mock mode (default): the mock build (`npm run build:mock`) on vite preview.
 * HTTP mode (`npm run e2e:http`): the real build (`npm run build`) served same-origin by the edge
 * service in Mode A with the fake sync server. The edge state is shared, so HTTP runs one test at a
 * time and each test resets it (e2e/helpers.ts).
 */
export function makeConfig(http: boolean) {
  const python = process.env.PYTHON ?? (process.platform === 'win32' ? '../.venv/Scripts/python.exe' : '../.venv/bin/python')
  return defineConfig({
    testDir: './e2e',
    timeout: 30_000,
    fullyParallel: !http,
    workers: http ? 1 : undefined,
    reporter: 'list',
    use: {
      baseURL: http ? 'http://127.0.0.1:8011' : 'http://localhost:4180',
      viewport: { width: 1024, height: 600 },
      hasTouch: true,
      browserName: 'chromium',
    },
    webServer: http
      ? { command: `"${python}" e2e/edge_server.py --port 8011`, url: 'http://127.0.0.1:8011/local/health', reuseExistingServer: false, timeout: 60_000 }
      : { command: 'npx vite preview --outDir dist-mock', url: 'http://localhost:4180', reuseExistingServer: false, timeout: 60_000 },
  })
}

export default makeConfig(process.env.E2E_MODE === 'http')
