import { HTTP, MOCK_ONLY, capture, expect, open, seed, startSession, test } from './helpers'

test.skip(HTTP, MOCK_ONLY)

test.beforeEach(async ({ page }) => seed(page))

test('session start failure shows a banner, preserves inputs, and succeeds on retry', async ({ page }) => {
  await open(page, '/session/operator', 'session-start-fail')
  await page.getByRole('button', { name: 'Skip' }).click()
  const nameField = page.getByLabel('Session name *')
  const varietyField = page.getByLabel('Rice variety (optional)')
  await nameField.fill('Batch A')
  await varietyField.fill('NSIC Rc 222')
  const startBtn = page.getByRole('button', { name: 'Start Session' })
  await startBtn.click()
  await expect(page.getByRole('alert')).toHaveText('Could not reach the edge service.')
  await expect(startBtn).toBeEnabled()
  await expect(nameField).toHaveValue('Batch A')
  await expect(varietyField).toHaveValue('NSIC Rc 222')
  await startBtn.click()
  await expect(page).toHaveURL(/#\/session\/[^/]+\/capture$/)
  await expect(page.getByText('Batch A')).toBeVisible()
})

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

test('delete failure keeps preview open with error and preserves pair until retry succeeds', async ({ page }) => {
  await open(page, '/home', 'delete-fail')
  await startSession(page)
  await capture(page)
  await expect(page.getByText('1 pairs captured')).toBeVisible()

  await page.getByRole('button', { name: 'Open sample 1' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('heading', { name: 'Sample 1' })).toBeVisible()
  await dialog.getByRole('button', { name: 'Delete sample' }).click()
  await page.getByRole('button', { name: 'Delete', exact: true }).click()

  await expect(dialog.getByRole('heading', { name: 'Sample 1' })).toBeVisible()
  await expect(dialog.getByRole('alert')).toHaveText('Could not reach the edge service.')
  await expect(page.getByText('1 pairs captured')).toBeVisible()

  await dialog.getByRole('button', { name: 'Delete sample' }).click()
  await page.getByRole('button', { name: 'Delete', exact: true }).click()

  await expect(dialog).toHaveCount(0)
  await expect(page.getByText('0 pairs captured')).toBeVisible()
  await expect(page.getByText('No samples yet')).toBeVisible()
})
