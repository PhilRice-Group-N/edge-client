import { expect, open, pressButton, seed, startSession, test } from './helpers'

test.beforeEach(async ({ page }) => seed(page))

test('the capture button captures a pair on the capture screen', async ({ page }) => {
  await open(page, '/home')
  await startSession(page)
  await pressButton(page)
  await expect(page.getByText('1 pairs captured')).toBeVisible()
  await pressButton(page)
  await expect(page.getByText('2 pairs captured')).toBeVisible()
})

test('a press before the capture screen opens does not capture', async ({ page }) => {
  await open(page, '/home')
  await pressButton(page)
  await startSession(page)
  await page.waitForTimeout(1000) // longer than a poll interval and a capture
  await expect(page.getByText('0 pairs captured')).toBeVisible()
})
