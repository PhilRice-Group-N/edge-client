import { HTTP, MOCK_ONLY, seed, test } from './helpers'
import { isMockOnly, scenes } from './scenes'

// Run with: SCREENSHOTS=1 npm run e2e -- e2e/screenshots.spec.ts
test.skip(!process.env.SCREENSHOTS, 'set SCREENSHOTS=1 to regenerate screenshots/')

for (const theme of ['dark', 'light'] as const) {
  for (const scene of scenes) {
    test(`screenshot: ${scene.name} (${theme})`, async ({ page }) => {
      test.skip(HTTP && isMockOnly(scene), MOCK_ONLY)
      await seed(page, { registered: scene.registered ?? true, theme })
      await scene.run(page, scene.scenario)
      await page.waitForTimeout(250)
      await page.screenshot({ path: `screenshots/${scene.name}.${theme}.png` })
    })
  }
}
