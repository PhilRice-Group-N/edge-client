import { expect, test } from '@playwright/test'
import { open, seed } from './helpers'

test.beforeEach(async ({ page }) => seed(page))

test('settings shows device rows and about without Roboflow fields', async ({ page }) => {
  await open(page, '/settings')
  await expect(page.getByText('Pairs on disk')).toBeVisible()
  await expect(page.getByText('GrainVision Edge')).toBeVisible()
  await expect(page.getByText('Rice chalkiness research screening, not an official grade')).toBeVisible()
  await page.getByRole('button', { name: /CONFIGURATION/ }).click()
  await expect(page.getByText('Roboflow')).toHaveCount(0)
  await page.getByLabel('Device Secret').fill('hunter2')
  await expect(page.getByLabel('Device Secret')).toHaveAttribute('type', 'password')
  await page.getByRole('button', { name: 'Show secret' }).click()
  await expect(page.getByLabel('Device Secret')).toHaveAttribute('type', 'text')
})

test('save configuration: failure then success', async ({ page }) => {
  await open(page, '/settings', 'save-fail')
  await page.getByRole('button', { name: /CONFIGURATION/ }).click()
  await page.getByLabel('API Base URL').fill('http://localhost:3002')
  await page.getByRole('button', { name: 'Save Configuration' }).click()
  await expect(page.getByRole('button', { name: 'Saving…' })).toBeVisible()
  await expect(page.getByRole('alert')).toHaveText('Save failed: check app permissions')
  await page.getByRole('button', { name: 'Save Configuration' }).click()
  await expect(page.getByText('Saved for this demo session. Settings reset when the app reloads.')).toBeVisible()
})

test('edge mode change is reflected in the device rows after save', async ({ page }) => {
  await open(page, '/settings')
  await page.getByRole('button', { name: /CONFIGURATION/ }).click()
  await page.getByRole('combobox', { name: 'Edge Mode' }).click()
  await page.getByRole('option', { name: 'Training' }).click()
  await page.getByRole('button', { name: 'Save Configuration' }).click()
  await expect(page.getByText('Saved for this demo session.')).toBeVisible()
  await expect(page.getByText('Training', { exact: true }).first()).toBeVisible()
})

test('theme persists after reload', async ({ page }) => {
  await open(page, '/settings')
  const html = page.locator('html')
  await expect(html).toHaveClass(/dark/)
  await page.getByRole('switch', { name: 'Dark mode' }).click()
  await expect(html).not.toHaveClass(/dark/)
  await expect(page.getByText('Light mode')).toBeVisible()
  await page.reload()
  await expect(page.getByText('Light mode')).toBeVisible()
  await expect(html).not.toHaveClass(/dark/)
})

test('reset device confirms then returns to region selection', async ({ page }) => {
  await open(page, '/settings')
  await page.getByRole('button', { name: 'Reset device (demo)' }).click()
  await expect(page.getByText('Reset device?')).toBeVisible()
  await page.getByRole('button', { name: 'Cancel' }).click()
  await page.getByRole('button', { name: 'Reset device (demo)' }).click()
  await page.getByRole('button', { name: 'Reset', exact: true }).click()
  await expect(page.getByText('Select Your Region')).toBeVisible()
})

test('prefers-reduced-motion zeroes splash progress fill and switch thumb transitionDuration', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await open(page, '/')
  const fill = page.getByRole('progressbar', { name: 'Loading' }).locator('> div')
  await expect(fill).toBeVisible()
  expect(await fill.evaluate((el) => getComputedStyle(el).transitionDuration)).toBe('0s')

  await open(page, '/settings')
  const thumb = page.getByRole('switch', { name: 'Dark mode' }).locator('> span')
  await expect(thumb).toBeVisible()
  expect(await thumb.evaluate((el) => getComputedStyle(el).transitionDuration)).toBe('0s')
})

test('saved config resets to defaults after reload, as the message says', async ({ page }) => {
  await open(page, '/settings')
  await page.getByRole('button', { name: /CONFIGURATION/ }).click()
  await page.getByLabel('API Base URL').fill('http://localhost:3002')
  await page.getByRole('button', { name: 'Save Configuration' }).click()
  await expect(page.getByText('Saved for this demo session. Settings reset when the app reloads.')).toBeVisible()
  await page.reload()
  await page.getByRole('button', { name: /CONFIGURATION/ }).click()
  await expect(page.getByLabel('API Base URL')).toHaveValue('http://localhost:3001')
})
