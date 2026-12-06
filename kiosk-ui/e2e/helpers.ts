import { expect, type Page } from '@playwright/test'

export const DEVICE = { id: '6d6d7340-0786-4438-afae-0c85246df650', name: 'Demo Pi (mock)', regionId: 'region-3', mode: 'production' }

/** Seeds a registered device (and optional theme) before the app loads. Existing values are kept across reloads. */
export async function seed(page: Page, opts: { registered?: boolean; theme?: 'dark' | 'light' } = {}) {
  const { registered = true, theme } = opts
  await page.addInitScript(
    ([dev, reg, th]) => {
      if (reg && !localStorage.getItem('gv.device')) localStorage.setItem('gv.device', dev as string)
      if (th && !localStorage.getItem('gv.theme')) localStorage.setItem('gv.theme', th as string)
    },
    [JSON.stringify(DEVICE), registered, theme ?? ''] as const,
  )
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
  await expect(page.getByText('Capturing…').first()).toBeVisible()
}
