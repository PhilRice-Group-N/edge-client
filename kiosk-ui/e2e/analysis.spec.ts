import { HTTP, MOCK_ONLY, capture, expect, open, seed, startSession, test } from './helpers'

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
    if (!HTTP) {
      await expect(page.getByRole('button', { name: 'Back' })).toBeDisabled()
      await expect(page.getByText('Switching NIR and white light, hold still')).toBeVisible()
    }
    await expect(page.getByText(`${i} pairs captured`)).toBeVisible()
  }
  await expect(page.getByTestId('pair-card')).toHaveCount(3)

  await page.getByRole('button', { name: 'Open sample 2' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Demo · synthetic data')).toBeVisible()
  await expect(page.getByText(/Sample 2 · .* · Synthetic/)).toBeVisible()
  const beforeRgb = await dialog.getByRole('img', { name: 'RGB image' }).getAttribute('src')
  await dialog.getByRole('button', { name: 'Recapture' }).click()
  if (!HTTP) {
    // The in-flight lock only lasts as long as the mock's capture delay.
    await expect(dialog.getByRole('button', { name: 'Capturing…' })).toBeDisabled()
    await expect(dialog.getByRole('button', { name: 'Delete sample' })).toBeDisabled()
    await expect(dialog.getByRole('button', { name: 'Close' })).toBeDisabled()
    await expect(dialog.getByRole('tab', { name: 'NIR 850 nm' })).toBeDisabled()
  }
  await expect(dialog.getByRole('button', { name: 'Recapture' })).toBeEnabled()
  await expect(dialog.getByRole('heading', { name: 'Sample 2' })).toBeVisible()
  await expect(dialog.getByRole('img', { name: 'RGB image' })).not.toHaveAttribute('src', beforeRgb!)
  await page.getByRole('tab', { name: 'NIR 850 nm' }).click()
  await expect(page.getByRole('img', { name: 'NIR 850 nm image' })).toBeVisible()
  await page.getByRole('tab', { name: 'Side by side' }).click()
  await expect(page.getByRole('img', { name: 'RGB image' })).toBeVisible()
  await dialog.getByRole('button', { name: 'Close' }).click()
  await expect(page.getByText('3 pairs captured')).toBeVisible()
  await page.getByRole('button', { name: 'Open sample 2' }).click()
  await page.getByRole('button', { name: 'Delete sample' }).click()
  await page.getByRole('button', { name: 'Delete', exact: true }).click()
  await expect(page.getByText('2 pairs captured')).toBeVisible()

  await page.getByRole('button', { name: 'Submit for Analysis →' }).click()
  if (!HTTP) {
    // The real service queues at once; only the mock delay holds the progress screen.
    await expect(page.getByText('Submitting for Analysis')).toBeVisible()
    await expect(page.getByText('Queuing 2 pairs…')).toBeVisible()
    await expect(page.getByText('Keep the device on until this finishes.')).toBeVisible()
  }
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

test('opening and closing sample preview during active capture keeps Submit and Back disabled until capture settles', async ({ page }) => {
  test.skip(HTTP, MOCK_ONLY)
  await open(page, '/home')
  await startSession(page)
  await capture(page)
  await expect(page.getByText('1 pairs captured')).toBeVisible()

  // Start a second capture (1.5s) and open/close Sample 1 preview before it finishes.
  await capture(page)
  const submitBtn = page.getByRole('button', { name: 'Submit for Analysis →' })
  const backBtn = page.getByRole('button', { name: 'Back' })
  await expect(submitBtn).toBeDisabled()
  await expect(backBtn).toBeDisabled()

  await page.getByRole('button', { name: 'Open sample 1' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('heading', { name: 'Sample 1' })).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Recapture' })).toBeDisabled()
  await expect(dialog.getByRole('button', { name: 'Delete sample' })).toBeDisabled()
  await expect(page.locator('button', { hasText: 'Submit for Analysis →' })).toBeDisabled()
  await dialog.getByRole('button', { name: 'Close' }).click()

  // Still mid-capture: Capturing… remains visible and Back + Submit remain disabled.
  await expect(page.getByText('Switching NIR and white light, hold still')).toBeVisible()
  await expect(backBtn).toBeDisabled()
  await expect(submitBtn).toBeDisabled()

  // Once the second capture settles, pair count is 2 and submission queues 2 pairs consistently.
  await expect(page.getByText('2 pairs captured')).toBeVisible()
  await expect(submitBtn).toBeEnabled()
  await submitBtn.click()
  await expect(page.getByText('Queuing 2 pairs…')).toBeVisible()
  await expect(page.getByText('Queuing 1 pairs…')).toHaveCount(0)
  await expect(page.getByText('Saved and queued for sync')).toBeVisible({ timeout: 10_000 })
})

const SAVED = 'Saved and queued for sync'

test('done route without a session redirects home', async ({ page }) => {
  await open(page, '/session/anything/done')
  await expect(page).toHaveURL(/#\/home$/)
  await expect(page.getByText(SAVED)).toHaveCount(0)
})

test('done route for an unsubmitted session redirects to capture', async ({ page }) => {
  await open(page, '/home')
  await startSession(page)
  await capture(page)
  await expect(page.getByText('1 pairs captured')).toBeVisible()
  const id = page.url().match(/#\/session\/([^/]+)\/capture/)![1]
  await open(page, `/session/${id}/done`)
  await expect(page).toHaveURL(new RegExp(`#/session/${id}/capture$`))
  await expect(page.getByText(SAVED)).toHaveCount(0)
})

test('done shows only after submit and not again after Back to Home', async ({ page }) => {
  await open(page, '/home')
  await startSession(page)
  await capture(page)
  await expect(page.getByText('1 pairs captured')).toBeVisible()
  const id = page.url().match(/#\/session\/([^/]+)\/capture/)![1]
  await page.getByRole('button', { name: 'Submit for Analysis →' }).click()
  await expect(page.getByText(SAVED)).toBeVisible({ timeout: 10_000 })
  await page.getByRole('button', { name: 'Back to Home' }).click()
  await expect(page).toHaveURL(/#\/home$/)
  await open(page, `/session/${id}/done`)
  await expect(page).toHaveURL(/#\/home$/)
  await expect(page.getByText(SAVED)).toHaveCount(0)
})

test('mismatched session id on submit or capture redirects home without submitting', async ({ page }) => {
  await open(page, '/home')
  await startSession(page)
  await capture(page)
  await expect(page.getByText('1 pairs captured')).toBeVisible()
  const id = page.url().match(/#\/session\/([^/]+)\/capture/)![1]

  await open(page, '/session/bogus/submit')
  await expect(page).toHaveURL(/#\/home$/)
  await expect(page.getByText(SAVED)).toHaveCount(0)

  await open(page, `/session/${id}/capture`)
  await expect(page.getByText('1 pairs captured')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Submit for Analysis →' })).toBeEnabled()

  await open(page, '/session/bogus/capture')
  await expect(page).toHaveURL(/#\/home$/)
})

test('capture and submit routes without a session redirect home', async ({ page }) => {
  await open(page, '/session/s1/capture')
  await expect(page).toHaveURL(/#\/home$/)
  await open(page, '/session/s1/submit')
  await expect(page).toHaveURL(/#\/home$/)
  await expect(page.getByText(SAVED)).toHaveCount(0)
})
