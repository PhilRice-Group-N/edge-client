import { HTTP, capture, expect, open, seed, startSession, test } from './helpers'

test.beforeEach(async ({ page }) => seed(page))

test('kiosk sample ID reaches the HTTP session and an acknowledged pair', async ({ page }) => {
  test.skip(!HTTP, 'requires the HTTP edge and fake sync server')
  const sampleId = '5a3b1e00-0000-4000-8000-000000000001'
  await open(page, '/home')
  await page.getByRole('button', { name: /Chalkiness Analysis/ }).click()
  await page.getByLabel('Operator name').fill('Juan Dela Cruz')
  await page.getByRole('button', { name: 'Continue' }).click()
  await page.getByLabel('Session name *').fill('Batch with sample')
  await page.getByLabel('Sample ID (optional)').fill(sampleId)
  const created = page.waitForRequest((request) => request.url().endsWith('/local/sessions') && request.method() === 'POST')
  await page.getByRole('button', { name: 'Start Session' }).click()
  expect((await created).postDataJSON()).toMatchObject({ sampleId })
  await expect(page.getByText('0 pairs captured')).toBeVisible()
  await capture(page)
  await expect(page.getByText('1 pairs captured')).toBeVisible()
  await page.getByRole('button', { name: 'Submit for Analysis →' }).click()
  await expect(page.getByText('Saved and queued for sync')).toBeVisible()
  await expect(async () => {
    const status = await (await page.request.get('/local/sync/status')).json()
    expect(status.counts).toMatchObject({ acknowledged: 1, failed: 0 })
  }).toPass({ timeout: 15_000 })
})

test('settings shows the real sync queue after a submission', async ({ page }) => {
  await open(page, '/home')
  await startSession(page)
  await capture(page)
  await expect(page.getByText('1 pairs captured')).toBeVisible()
  await page.getByRole('button', { name: 'Submit for Analysis →' }).click()
  await expect(page.getByText('Saved and queued for sync')).toBeVisible({ timeout: 10_000 })

  // Same-document navigation: a reload would drop the mock's in-memory queue.
  await page.evaluate(() => (location.hash = '#/settings'))
  const row = page.getByText('Sync queue').locator('..')
  if (HTTP) {
    // The fake sync server acknowledges in the background; Settings reads the status when it opens.
    await expect(async () => {
      await page.reload()
      await expect(row).toContainText('0 queued · 1 sent', { timeout: 1_000 })
    }).toPass({ timeout: 15_000 })
  } else {
    await expect(row).toContainText('1 queued · 0 sent (sync off)')
  }
})
