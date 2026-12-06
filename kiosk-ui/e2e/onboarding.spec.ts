import { expect, test } from '@playwright/test'
import { open, seed } from './helpers'

test.describe('onboarding', () => {
  test('splash then register a device in a region', async ({ page }) => {
    await open(page, '/')
    await expect(page.getByText('Rice chalkiness research screening')).toBeVisible()
    await expect(page.getByText('Select Your Region')).toBeVisible()
    await expect(page.getByText('Loading regions…')).toBeVisible()
    await page.getByRole('combobox', { name: 'Region' }).click()
    await page.getByRole('option', { name: 'Central Luzon' }).click()
    await page.getByRole('button', { name: 'Register Device' }).click()
    await expect(page.getByRole('button', { name: 'Registering…' })).toBeVisible()
    await expect(page.getByText('Device Ready')).toBeVisible()
    await expect(page.getByText('QR placeholder')).toBeVisible()
    await expect(page.getByText('6d6d7340-0786-4438-afae-0c85246df650')).toBeVisible()
    await page.getByRole('button', { name: 'Start Using →' }).click()
    await expect(page.getByText('Select Mode')).toBeVisible()
    await expect(page.getByText('Demo · synthetic data')).toBeVisible()
  })

  test('regions offline shows the error and Retry loads regions and registers', async ({ page }) => {
    await page.goto('/?fresh=1&scenario=regions-offline#/setup/region')
    const registerBtn = page.getByRole('button', { name: 'Register Device' })
    await expect(registerBtn).toBeDisabled()
    await expect(page.getByRole('alert')).toHaveText(/Could not reach the edge service\./)
    await expect(registerBtn).toBeDisabled()
    await page.getByRole('button', { name: 'Retry' }).click()
    await page.getByRole('combobox', { name: 'Region' }).click()
    await page.getByRole('option', { name: 'Central Luzon' }).click()
    await registerBtn.click()
    await expect(page.getByText('Device Ready')).toBeVisible()
  })

  test('register offline shows the error and Retry succeeds', async ({ page }) => {
    await open(page, '/setup/region', 'register-offline')
    await page.getByRole('combobox', { name: 'Region' }).click()
    await page.getByRole('option', { name: 'Ilocos Region' }).click()
    await page.getByRole('button', { name: 'Register Device' }).click()
    await expect(page.getByRole('alert')).toHaveText(/Could not reach the edge service\./)
    await page.getByRole('button', { name: 'Retry' }).click()
    await expect(page.getByText('Device Ready')).toBeVisible()
  })

  test('claim an existing device (success)', async ({ page }) => {
    await open(page, '/setup/region')
    await page.getByRole('button', { name: 'Claim an existing device →' }).click()
    const claim = page.getByRole('button', { name: 'Claim Device' })
    await expect(page.getByText('Format: 8-4-4-4-12 characters')).toBeVisible()
    await expect(claim).toBeDisabled()
    await page.getByLabel('Device ID').fill('3f2504e0-4f89-11d3-9a0c-0305e82c3301')
    await expect(claim).toBeEnabled()
    await claim.click()
    await expect(page.getByRole('button', { name: 'Claiming…' })).toBeVisible()
    await expect(page.getByText('Device Ready')).toBeVisible()
    await expect(page.getByText('3f2504e0-4f89-11d3-9a0c-0305e82c3301')).toBeVisible()
  })

  test('claim not found', async ({ page }) => {
    await open(page, '/setup/claim', 'claim-not-found')
    await page.getByLabel('Device ID').fill('3f2504e0-4f89-11d3-9a0c-0305e82c3301')
    await page.getByRole('button', { name: 'Claim Device' }).click()
    await expect(page.getByRole('alert')).toHaveText('Device not found')
  })

  test('claim offline disables controls while busy, shows unreachable error, then succeeds on retry', async ({ page }) => {
    await page.goto('/?fresh=1&scenario=register-offline#/setup/claim')
    const input = page.getByLabel('Device ID')
    const back = page.getByRole('button', { name: 'Back' })
    await input.fill('3f2504e0-4f89-11d3-9a0c-0305e82c3301')
    await page.getByRole('button', { name: 'Claim Device' }).click()
    await expect(page.getByRole('button', { name: 'Claiming…' })).toBeVisible()
    await expect(back).toBeDisabled()
    await expect(input).toBeDisabled()
    await expect(page.getByRole('alert')).toHaveText('Could not reach the edge service.')
    await expect(back).toBeEnabled()
    await expect(input).toBeEnabled()
    await page.getByRole('button', { name: 'Claim Device' }).click()
    await expect(page.getByText('Device Ready')).toBeVisible()
    await expect(page.getByText('3f2504e0-4f89-11d3-9a0c-0305e82c3301')).toBeVisible()
  })

  test('registered device skips setup; unknown routes go home', async ({ page }) => {
    await seed(page)
    await open(page, '/')
    await expect(page.getByText('Select Mode')).toBeVisible()
    await open(page, '/nowhere')
    await expect(page.getByText('Select Mode')).toBeVisible()
  })

  test('unregistered device is redirected to the splash and setup', async ({ page }) => {
    await open(page, '/home')
    await expect(page.getByText('Select Your Region')).toBeVisible()
  })

  test('malformed saved registration clears gv.device, keeps gv.theme, and goes to region setup', async ({ page }) => {
    await page.addInitScript(() => {
      localStorage.setItem('gv.device', '{bad')
      localStorage.setItem('gv.theme', 'light')
    })
    await open(page, '/')
    await expect(page).toHaveURL(/#\/setup\/region$/)
    await expect(page.getByText('Select Your Region')).toBeVisible()
    await expect(page.locator('html')).not.toHaveClass(/dark/)
    expect(await page.evaluate(() => localStorage.getItem('gv.theme'))).toBe('light')
    expect(await page.evaluate(() => localStorage.getItem('gv.device'))).toBeNull()
  })

  test('invalid saved registration structure clears gv.device, keeps gv.theme, and goes to region setup', async ({ page }) => {
    await page.addInitScript(() => {
      localStorage.setItem('gv.device', JSON.stringify({ id: 42 }))
      localStorage.setItem('gv.theme', 'light')
    })
    await open(page, '/')
    await expect(page).toHaveURL(/#\/setup\/region$/)
    await expect(page.getByText('Select Your Region')).toBeVisible()
    await expect(page.locator('html')).not.toHaveClass(/dark/)
    expect(await page.evaluate(() => localStorage.getItem('gv.theme'))).toBe('light')
    expect(await page.evaluate(() => localStorage.getItem('gv.device'))).toBeNull()
  })
})
