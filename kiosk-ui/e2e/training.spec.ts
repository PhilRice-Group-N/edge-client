import { HTTP, MOCK_ONLY, expect, open, seed, test } from './helpers'

test.beforeEach(async ({ page }) => seed(page))

test('training capture updates counts and last capture', async ({ page }) => {
  await open(page, '/home')
  await page.getByRole('button', { name: /Training Data Capture/ }).click()
  await expect(page.getByText('Training', { exact: true })).toBeVisible()
  await expect(page.getByText('Capture button active: press the physical button or Capture to save a paired sample for dataset export')).toBeVisible()
  await expect(page.getByText('Last capture: —')).toBeVisible()
  await page.getByRole('button', { name: 'Capture Pair' }).click()
  if (!HTTP) await expect(page.getByText('Capturing…').first()).toBeVisible()
  await expect(page.getByText('Saved for export').locator('..').getByText('1', { exact: true })).toBeVisible()
  await expect(page.getByText('Last capture: —')).toHaveCount(0)
  await page.getByRole('button', { name: 'Done' }).click()
  await expect(page.getByText('Select Mode')).toBeVisible()
})

test('training error shows a banner and Try again recovers', async ({ page }) => {
  test.skip(HTTP, MOCK_ONLY)
  await open(page, '/training', 'training-fail')
  await page.getByRole('button', { name: 'Capture Pair' }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByText('Captured', { exact: true }).locator('..').getByText('1', { exact: true })).toBeVisible()
})
