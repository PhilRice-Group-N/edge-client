import { test as base, expect, type Page } from '@playwright/test'

export { expect }

/** E2E_MODE=http runs the specs against the edge service (Mode A + fake sync server) instead of the mocks. */
export const HTTP = process.env.E2E_MODE === 'http'
export const MOCK_ONLY = 'needs mock-only behaviour (?scenario= failure injection, mock delays or browser-stored registration)'

/** Every test starts from empty edge storage in HTTP mode (the e2e-only reset in e2e/edge_server.py). */
export const test = base.extend({
  page: async ({ page }, run) => {
    if (HTTP) expect((await page.request.post('/__e2e/reset')).ok()).toBe(true)
    await run(page)
  },
})

export const DEVICE = { id: '6d6d7340-0786-4438-afae-0c85246df650', name: 'Demo Pi (mock)', regionId: 'region-3', mode: 'production' }

/** Seeds a registered device (and optional theme) before the app loads. Existing values are kept across reloads. */
export async function seed(page: Page, opts: { registered?: boolean; theme?: 'dark' | 'light' } = {}) {
  const { registered = true, theme } = opts
  if (HTTP && registered) expect((await page.request.post('/local/device/register', { data: { regionId: DEVICE.regionId } })).ok()).toBe(true)
  await page.addInitScript(
    ([dev, reg, th]) => {
      if (reg && !localStorage.getItem('gv.device')) localStorage.setItem('gv.device', dev as string)
      if (th && !localStorage.getItem('gv.theme')) localStorage.setItem('gv.theme', th as string)
    },
    [JSON.stringify(DEVICE), registered && !HTTP, theme ?? ''] as const,
  )
}

/**
 * Resolves on the next button-events poll answer in HTTP mode (at once with the mocks). Start it before
 * opening a capture screen and await it before pressing: until the first (baseline) poll answers, a press
 * counts as from before the screen opened and is ignored.
 */
export const nextButtonPoll = (page: Page) => (HTTP ? page.waitForResponse((r) => r.url().includes('/local/capture/button-events')).then(() => undefined) : Promise.resolve())

/** Presses the capture button: the `b` key in mock builds, the backend's simulated press in HTTP mode. */
export async function pressButton(page: Page) {
  if (HTTP) expect((await page.request.post('/__e2e/press')).ok()).toBe(true)
  else await page.keyboard.press('b')
}

export const open = (page: Page, hash: string, scenario = '') => page.goto(`/${scenario ? `?scenario=${scenario}` : ''}#${hash}`)

export async function startSession(page: Page, name = 'Demo Batch A', variety = '') {
  await page.getByRole('button', { name: /Chalkiness Analysis/ }).click()
  await page.getByLabel('Operator name').fill('Juan Dela Cruz')
  await page.getByRole('button', { name: 'Continue' }).click()
  await page.getByLabel('Session name *').fill(name)
  if (variety) await page.getByLabel('Rice variety (optional)').fill(variety)
  await page.getByRole('button', { name: 'Start Session' }).click()
  await expect(page.getByText('0 pairs captured')).toBeVisible()
}

export async function capture(page: Page) {
  await page.getByRole('button', { name: 'Capture Pair' }).click()
  // The real service can finish before the transient state is seen; callers wait for the pair count.
  if (!HTTP) await expect(page.getByText('Capturing…').first()).toBeVisible()
}
