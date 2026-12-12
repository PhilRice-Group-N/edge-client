import type { Page } from '@playwright/test'
import { expect, open, seed, test } from './helpers'

const LIGHT_BG = 'rgb(243, 241, 231)'

async function holdAssetsJs(page: Page) {
  let released = false
  let notifyRequested!: () => void
  const requested = new Promise<void>((resolve) => {
    notifyRequested = resolve
  })
  await page.route('**/assets/*.js', async (route) => {
    notifyRequested()
    await new Promise((resolve) => setTimeout(resolve, 1500))
    released = true
    await route.continue()
  })
  return {
    requested,
    isReleased: () => released,
  }
}

async function readPaintBeforeJs(page: Page, hold: Awaited<ReturnType<typeof holdAssetsJs>>) {
  await hold.requested
  await page.waitForFunction(() => Boolean(document.body) && document.styleSheets.length > 0)
  const state = await page.evaluate(() => ({
    hasDark: document.documentElement.classList.contains('dark'),
    bg: getComputedStyle(document.body).backgroundColor,
  }))
  expect(hold.isReleased(), 'inspected before /assets/*.js resolved').toBe(false)
  return state
}

test('(a) stored light paints light before app JS resolves', async ({ page }) => {
  await seed(page, { theme: 'light' })
  const hold = await holdAssetsJs(page)
  await page.goto('/#/', { waitUntil: 'commit' })
  const beforeJs = await readPaintBeforeJs(page, hold)
  expect(beforeJs.hasDark).toBe(false)
  expect(beforeJs.bg).toBe(LIGHT_BG)
  await page.waitForLoadState('load')
  await expect(page.locator('html')).not.toHaveClass(/dark/)
})

test('(b) no stored theme defaults to dark before app JS resolves', async ({ page }) => {
  await seed(page)
  const hold = await holdAssetsJs(page)
  await page.goto('/#/', { waitUntil: 'commit' })
  const beforeJs = await readPaintBeforeJs(page, hold)
  expect(beforeJs.hasDark).toBe(true)
  expect(beforeJs.bg).not.toBe(LIGHT_BG)
  await page.waitForLoadState('load')
  await expect(page.locator('html')).toHaveClass(/dark/)
})

test('(c) invalid stored theme falls back to dark before app JS resolves', async ({ page }) => {
  await seed(page)
  await page.addInitScript(() => {
    if (!localStorage.getItem('gv.theme')) localStorage.setItem('gv.theme', 'blue')
  })
  const hold = await holdAssetsJs(page)
  await page.goto('/#/', { waitUntil: 'commit' })
  const beforeJs = await readPaintBeforeJs(page, hold)
  expect(beforeJs.hasDark).toBe(true)
  expect(beforeJs.bg).not.toBe(LIGHT_BG)
  await page.waitForLoadState('load')
  await expect(page.locator('html')).toHaveClass(/dark/)
})

test('(d) toggling to light in Settings persists before app JS on reload', async ({ page }) => {
  await seed(page)
  await open(page, '/settings')
  await page.getByRole('switch', { name: 'Dark mode' }).click()
  await expect(page.locator('html')).not.toHaveClass(/dark/)

  const hold = await holdAssetsJs(page)
  await page.reload({ waitUntil: 'commit' })
  const beforeJs = await readPaintBeforeJs(page, hold)
  expect(beforeJs.hasDark).toBe(false)
  expect(beforeJs.bg).toBe(LIGHT_BG)
  await page.waitForLoadState('load')
  await expect(page.locator('html')).not.toHaveClass(/dark/)
  await expect(page.getByText('Light mode')).toBeVisible()
})
