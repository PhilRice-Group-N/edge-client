import { expect, test, type Locator, type Page } from '@playwright/test'
import { open, seed } from './helpers'

const EXPECTED_RING_RGB = {
  light: 'rgb(4, 120, 87)',
  dark: 'rgb(110, 231, 183)',
} as const

async function tabUntilFocused(page: Page, target: Locator, maxTabs = 15) {
  for (let i = 0; i < maxTabs; i++) {
    await page.keyboard.press('Tab')
    if (await target.evaluate((el) => el === document.activeElement)) return
  }
  throw new Error('Target did not receive focus within expected Tab sequence')
}

async function readOutline(target: Locator) {
  return target.evaluate((el) => {
    const cs = getComputedStyle(el)
    const probe = document.createElement('span')
    probe.style.color = 'var(--focus-ring)'
    document.body.appendChild(probe)
    const tokenColor = getComputedStyle(probe).color
    probe.remove()
    return {
      focusVisible: el.matches(':focus-visible'),
      outlineStyle: cs.outlineStyle,
      outlineWidth: parseFloat(cs.outlineWidth),
      outlineColor: cs.outlineColor,
      tokenColor,
    }
  })
}

for (const theme of ['dark', 'light'] as const) {
  test(`keyboard Tab shows >=2px --focus-ring outline on Button, Field input, Select trigger, and Switch (${theme})`, async ({ page }) => {
    await seed(page, { theme })
    await open(page, '/settings')
    await page.getByRole('button', { name: /CONFIGURATION/ }).click()
    await expect(page.getByLabel('API Base URL')).toBeVisible()
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur())

    const controls: { name: string; locator: Locator }[] = [
      { name: 'Button (Back)', locator: page.getByRole('button', { name: 'Back' }) },
      { name: 'Switch (Dark mode)', locator: page.getByRole('switch', { name: 'Dark mode' }) },
      { name: 'Field input (API Base URL)', locator: page.getByLabel('API Base URL') },
      { name: 'Select trigger (Edge Mode)', locator: page.getByRole('combobox', { name: 'Edge Mode' }) },
      { name: 'Button (Save Configuration)', locator: page.getByRole('button', { name: 'Save Configuration' }) },
    ]

    for (const control of controls) {
      await tabUntilFocused(page, control.locator)
      await expect(control.locator, `${control.name} settles on ${theme} --focus-ring`).toHaveCSS('outline-color', EXPECTED_RING_RGB[theme])
      const info = await readOutline(control.locator)
      expect(info.focusVisible, `${control.name} matches :focus-visible`).toBe(true)
      expect(info.outlineStyle, `${control.name} outline-style`).toBe('solid')
      expect(info.outlineWidth, `${control.name} outline-width >= 2px`).toBeGreaterThanOrEqual(2)
      expect(info.outlineColor, `${control.name} outline-color matches var(--focus-ring)`).toBe(info.tokenColor)
    }
  })
}
