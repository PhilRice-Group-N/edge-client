import { HTTP, expect, nextButtonPoll, open, pressButton, seed, startSession, test } from './helpers'

test.beforeEach(async ({ page }) => seed(page))

test('the capture button captures a pair on the capture screen', async ({ page }) => {
  await open(page, '/home')
  const baseline = nextButtonPoll(page)
  await startSession(page)
  await baseline
  await pressButton(page)
  await expect(page.getByText('1 pairs captured')).toBeVisible()
  await pressButton(page)
  await expect(page.getByText('2 pairs captured')).toBeVisible()
})

test('a press before the capture screen opens does not capture', async ({ page }) => {
  await open(page, '/home')
  await pressButton(page)
  const baseline = nextButtonPoll(page)
  await startSession(page)
  await baseline
  // One more poll after the baseline: the early press has been seen and ignored, not just not yet fetched.
  if (HTTP) await nextButtonPoll(page)
  else await page.waitForTimeout(500)
  await expect(page.getByText('0 pairs captured')).toBeVisible()
})
