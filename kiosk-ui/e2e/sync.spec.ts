import { HTTP, capture, expect, open, seed, startSession, test } from './helpers'

test.beforeEach(async ({ page }) => seed(page))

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
