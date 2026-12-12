import type { Page } from '@playwright/test'
import { HTTP, MOCK_ONLY, expect, seed, test } from './helpers'
import { isMockOnly, scenes } from './scenes'

const INTERACTIVE = 'button, a, [role=button], input, [role=combobox], [role=switch], [role=tab]'
const FORBIDDEN = [
  'Grade Rice',
  'Submit for Grading',
  'grading results',
  'Grading System',
  'Grade:',
  "Who's grading",
  'Start Grading',
  'PNS/BAFS',
  'Roboflow',
  'on-device inference',
  'chalkiness result',
]

async function audit(page: Page, origin: string, requests: string[]) {
  // (a) touch targets
  const small = await page.evaluate((sel) => {
    const out: string[] = []
    document.querySelectorAll<HTMLElement>(sel).forEach((el) => {
      const r = el.getBoundingClientRect()
      if (r.width === 0 && r.height === 0) return
      if (getComputedStyle(el).visibility === 'hidden') return
      const textInput = el instanceof HTMLInputElement && ['text', 'password', 'search', 'email', 'url'].includes(el.type)
      const ok = textInput ? r.height >= 56 : r.width >= 56 && r.height >= 56
      if (!ok)
        out.push(`${el.tagName.toLowerCase()} "${(el.getAttribute('aria-label') || el.textContent || '').trim().slice(0, 30)}" ${Math.round(r.width)}x${Math.round(r.height)}`)
    })
    return out
  }, INTERACTIVE)
  expect(small, 'elements under 56px').toEqual([])

  // (b) layout fits 1024x600; no page-level scroll
  const dims = await page.evaluate(() => ({
    w: document.documentElement.scrollWidth,
    h: document.documentElement.scrollHeight,
    bw: document.body.scrollWidth,
    bh: document.body.scrollHeight,
  }))
  expect(dims.w).toBeLessThanOrEqual(1024)
  expect(dims.bw).toBeLessThanOrEqual(1024)
  expect(dims.h).toBeLessThanOrEqual(600)
  expect(dims.bh).toBeLessThanOrEqual(600)
  const overflowing = await page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('body *')]
      .filter(
        (el) =>
          el.scrollHeight > el.clientHeight + 1 &&
          ['auto', 'scroll'].includes(getComputedStyle(el).overflowY) &&
          !el.hasAttribute('data-scroll') &&
          !el.hasAttribute('data-radix-select-viewport'),
      )
      .map((el) => el.tagName + '.' + el.className),
  )
  expect(overflowing, 'unmarked scroll containers that scroll').toEqual([])

  // (c) no off-origin requests
  expect(requests.filter((u) => !u.startsWith(origin) && !u.startsWith('data:') && !u.startsWith('blob:'))).toEqual([])

  // (d) no forbidden claims
  const text = await page.evaluate(() => document.body.innerText)
  for (const phrase of FORBIDDEN) expect(text, `forbidden phrase "${phrase}"`).not.toContain(phrase)
}

for (const theme of ['dark', 'light'] as const) {
  for (const scene of scenes) {
    test(`ui rules: ${scene.name} (${theme})`, async ({ page, baseURL }) => {
      test.skip(HTTP && isMockOnly(scene), MOCK_ONLY)
      const requests: string[] = []
      page.on('request', (r) => requests.push(r.url()))
      await seed(page, { registered: scene.registered ?? true, theme })
      await scene.run(page, scene.scenario)
      await expect(page.locator('html')).toHaveClass(theme === 'dark' ? /dark/ : /^$/)
      await audit(page, new URL(baseURL!).origin, requests)
    })
  }
}
