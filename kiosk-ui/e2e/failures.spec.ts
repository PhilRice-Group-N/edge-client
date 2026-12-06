import { expect, test } from '@playwright/test'
import { capture, open, seed, startSession } from './helpers'

test.beforeEach(async ({ page }) => seed(page))

test('capture timeout shows a banner and Try again succeeds', async ({ page }) => {
  await open(page, '/home', 'capture-timeout')
  await startSession(page)
  await capture(page)
  await expect(page.getByRole('alert')).toHaveText(/Capture timed out\. The camera may be stuck: restart the device\./)
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByText('1 pairs captured')).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('QC failure shows a banner and recapture succeeds', async ({ page }) => {
  await open(page, '/home', 'capture-qc-fail')
  await startSession(page)
  await capture(page)
  await expect(page.getByRole('alert')).toHaveText(/Capture QC failed \(blur or saturation\)\. Recapture this sample\./)
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByText('1 pairs captured')).toBeVisible()
})

test('submit failure then Retry succeeds; Back to session works', async ({ page }) => {
  await open(page, '/home', 'submit-fail')
  await startSession(page)
  await capture(page)
  await expect(page.getByText('1 pairs captured')).toBeVisible()
  await page.getByRole('button', { name: 'Submit for Analysis →' }).click()
  await expect(page.getByRole('alert')).toHaveText(/Could not queue the session\./)
  await expect(page.getByRole('button', { name: 'Back to session' })).toBeVisible()
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect(page.getByText('Saved and queued for sync')).toBeVisible({ timeout: 10_000 })
})

test('Back to session returns to capture with pairs intact', async ({ page }) => {
  await open(page, '/home', 'submit-fail')
  await startSession(page)
  await capture(page)
  await expect(page.getByText('1 pairs captured')).toBeVisible()
  await page.getByRole('button', { name: 'Submit for Analysis →' }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  await page.getByRole('button', { name: 'Back to session' }).click()
  await expect(page.getByText('1 pairs captured')).toBeVisible()
})
