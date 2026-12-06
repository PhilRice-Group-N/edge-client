import { expect, test } from '@playwright/test'
import { capture, open, seed, startSession } from './helpers'

test.beforeEach(async ({ page }) => seed(page))

test('full analysis flow with 3 captures, preview, submit and done', async ({ page }) => {
  await open(page, '/home')
  await page.getByRole('button', { name: /Chalkiness Analysis/ }).click()
  await expect(page.getByText('Step 1 of 2 · Operator').first()).toBeVisible()
  await expect(page.getByText("Who's operating?")).toBeVisible()
  await page.getByLabel('Operator name').fill('Juan Dela Cruz')
  await page.getByRole('button', { name: 'Clear' }).click()
  await expect(page.getByLabel('Operator name')).toHaveValue('')
  await page.getByRole('button', { name: 'Skip' }).click()

  await expect(page.getByText('Session details')).toBeVisible()
  await page.getByRole('button', { name: 'Start Session' }).click()
  await expect(page.getByText('Session name is required')).toBeVisible()
  await page.getByLabel('Session name *').fill('Demo Batch A')
  await page.getByLabel('Rice variety (optional)').fill('Sinandomeng')
  await expect(page.getByText('Stored as Sinandomeng_YYYYMMDD_HHmmss')).toBeVisible()
  await page.getByRole('button', { name: 'Start Session' }).click()

  await expect(page.getByText('Demo Batch A')).toBeVisible()
  await expect(page.getByText('No samples yet')).toBeVisible()
  await expect(page.getByText('Preview unavailable')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Submit for Analysis →' })).toBeDisabled()

  for (let i = 1; i <= 3; i++) {
    await capture(page)
    await expect(page.getByRole('button', { name: 'Back' })).toBeDisabled()
    await expect(page.getByText('Switching NIR and white light, hold still')).toBeVisible()
    await expect(page.getByText(`${i} pairs captured`)).toBeVisible()
  }
  await expect(page.getByTestId('pair-card')).toHaveCount(3)

  await page.getByRole('button', { name: 'Open sample 2' }).click()
  await expect(page.getByText(/Sample 2 · .* · Synthetic/)).toBeVisible()
  await page.getByRole('tab', { name: 'NIR 850 nm' }).click()
  await expect(page.getByRole('img', { name: 'NIR 850 nm image' })).toBeVisible()
  await page.getByRole('tab', { name: 'Side by side' }).click()
  await expect(page.getByRole('img', { name: 'RGB image' })).toBeVisible()
  await page.getByRole('button', { name: 'Delete sample' }).click()
  await page.getByRole('button', { name: 'Delete', exact: true }).click()
  await expect(page.getByText('2 pairs captured')).toBeVisible()

  await page.getByRole('button', { name: 'Submit for Analysis →' }).click()
  await expect(page.getByText('Submitting for Analysis')).toBeVisible()
  await expect(page.getByText('Queuing 2 pairs…')).toBeVisible()
  await expect(page.getByText('Keep the device on until this finishes.')).toBeVisible()
  await expect(page.getByText('Saved and queued for sync')).toBeVisible({ timeout: 10_000 })
  await expect(page.getByText('Results appear in the dashboard after host analysis.')).toBeVisible()
  await page.getByRole('button', { name: 'Back to Home' }).click()
  await expect(page.getByText('Select Mode')).toBeVisible()
})

test('back with captured pairs asks to discard', async ({ page }) => {
  await open(page, '/home')
  await startSession(page)
  await capture(page)
  await expect(page.getByText('1 pairs captured')).toBeVisible()
  await page.getByRole('button', { name: 'Back' }).click()
  await expect(page.getByText('Discard this session?')).toBeVisible()
  await page.getByRole('button', { name: 'Cancel' }).click()
  await expect(page.getByText('1 pairs captured')).toBeVisible()
  await page.getByRole('button', { name: 'Back' }).click()
  await page.getByRole('button', { name: 'Discard' }).click()
  await expect(page.getByText('Select Mode')).toBeVisible()
})
