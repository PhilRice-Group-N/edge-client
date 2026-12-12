import { expect, type Page } from '@playwright/test'
import { capture, open, startSession } from './helpers'

/** `mockOnly`: the scene shows a transient state that only the mock delays hold long enough to see. */
export type Scene = { name: string; scenario?: string; registered?: boolean; mockOnly?: boolean; run: (page: Page, scenario?: string) => Promise<void> }

/** Scenes the HTTP run skips: failure injection (`scenario`) and transient states. */
export const isMockOnly = (s: Scene) => !!(s.scenario || s.mockOnly)

const pickRegion = async (page: Page, name = 'Central Luzon') => {
  await page.getByRole('combobox', { name: 'Region' }).click()
  await page.getByRole('option', { name }).click()
}
const config = (page: Page) => page.getByRole('button', { name: /CONFIGURATION/ }).click()
const toSession = async (page: Page, scenario?: string) => {
  await open(page, '/home', scenario)
  await startSession(page)
}

/** Every main screen and every error state, in the state the screenshots and UI-rule audits use. */
export const scenes: Scene[] = [
  {
    name: 'splash',
    registered: false,
    run: async (p) => {
      await open(p, '/')
      await expect(p.getByRole('progressbar')).toBeVisible()
    },
  },
  {
    name: 'setup-region-loading',
    registered: false,
    scenario: 'regions-loading-slow',
    run: async (p, s) => {
      await open(p, '/setup/region', s)
      await expect(p.getByText('Loading regions…')).toBeVisible()
    },
  },
  {
    name: 'setup-region-empty',
    registered: false,
    run: async (p) => {
      await open(p, '/setup/region')
      await expect(p.getByRole('combobox', { name: 'Region' })).toBeVisible()
    },
  },
  {
    name: 'setup-region-open',
    registered: false,
    run: async (p) => {
      await open(p, '/setup/region')
      await p.getByRole('combobox', { name: 'Region' }).click()
      await expect(p.getByRole('option', { name: 'Cagayan Valley' })).toBeVisible()
    },
  },
  {
    name: 'setup-region-registering',
    mockOnly: true,
    registered: false,
    run: async (p) => {
      await open(p, '/setup/region')
      await pickRegion(p)
      await p.getByRole('button', { name: 'Register Device' }).click()
      await expect(p.getByRole('button', { name: 'Registering…' })).toBeVisible()
    },
  },
  {
    name: 'setup-region-error',
    registered: false,
    scenario: 'register-offline',
    run: async (p, s) => {
      await open(p, '/setup/region', s)
      await pickRegion(p)
      await p.getByRole('button', { name: 'Register Device' }).click()
      await expect(p.getByRole('alert')).toBeVisible()
    },
  },
  {
    name: 'setup-claim',
    registered: false,
    run: async (p) => {
      await open(p, '/setup/claim')
      await p.getByLabel('Device ID').fill('3f2504e0-4f89-11d3-9a0c-0305e82c3301')
    },
  },
  {
    name: 'setup-claim-not-found',
    registered: false,
    scenario: 'claim-not-found',
    run: async (p, s) => {
      await open(p, '/setup/claim', s)
      await p.getByLabel('Device ID').fill('3f2504e0-4f89-11d3-9a0c-0305e82c3301')
      await p.getByRole('button', { name: 'Claim Device' }).click()
      await expect(p.getByRole('alert')).toHaveText('Device not found')
    },
  },
  {
    name: 'setup-ready',
    run: async (p) => {
      await open(p, '/setup/ready')
      await expect(p.getByText('Device Ready')).toBeVisible()
    },
  },
  {
    name: 'home',
    run: async (p) => {
      await open(p, '/home')
      await expect(p.getByText('Select Mode')).toBeVisible()
    },
  },
  {
    name: 'settings',
    run: async (p) => {
      await open(p, '/settings')
      await expect(p.getByText('Pairs on disk')).toBeVisible()
    },
  },
  {
    name: 'settings-config-expanded',
    run: async (p) => {
      await open(p, '/settings')
      await config(p)
      await expect(p.getByLabel('API Base URL')).toBeVisible()
    },
  },
  {
    name: 'settings-saving',
    mockOnly: true,
    run: async (p) => {
      await open(p, '/settings')
      await config(p)
      await p.getByRole('button', { name: 'Save Configuration' }).click()
      await expect(p.getByRole('button', { name: 'Saving…' })).toBeVisible()
    },
  },
  {
    name: 'settings-saved',
    run: async (p) => {
      await open(p, '/settings')
      await config(p)
      await p.getByRole('button', { name: 'Save Configuration' }).click()
      await expect(p.getByText('Saved for this demo session. Settings reset when the app reloads.')).toBeVisible()
    },
  },
  {
    name: 'settings-save-failed',
    scenario: 'save-fail',
    run: async (p, s) => {
      await open(p, '/settings', s)
      await config(p)
      await p.getByRole('button', { name: 'Save Configuration' }).click()
      await expect(p.getByRole('alert')).toBeVisible()
    },
  },
  {
    name: 'session-operator',
    run: async (p) => {
      await open(p, '/session/operator')
      await expect(p.getByText("Who's operating?")).toBeVisible()
    },
  },
  {
    name: 'session-operator-filled',
    run: async (p) => {
      await open(p, '/session/operator')
      await p.getByLabel('Operator name').fill('Juan Dela Cruz')
      await expect(p.getByRole('button', { name: 'Clear' })).toBeVisible()
    },
  },
  {
    name: 'session-details',
    run: async (p) => {
      await open(p, '/session/details')
      await p.getByLabel('Session name *').fill('Demo Batch A')
      await p.getByLabel('Rice variety (optional)').fill('Sinandomeng')
    },
  },
  {
    name: 'session-details-required',
    run: async (p) => {
      await open(p, '/session/details')
      await p.getByRole('button', { name: 'Start Session' }).click()
      await expect(p.getByRole('alert')).toBeVisible()
    },
  },
  {
    name: 'capture-empty',
    run: async (p) => {
      await toSession(p)
      await expect(p.getByText('No samples yet')).toBeVisible()
    },
  },
  {
    name: 'capture-capturing',
    mockOnly: true,
    run: async (p) => {
      await toSession(p)
      await capture(p)
    },
  },
  {
    name: 'capture-batches',
    run: async (p) => {
      await toSession(p)
      for (let i = 1; i <= 3; i++) {
        await capture(p)
        await expect(p.getByText(`${i} pairs captured`)).toBeVisible()
      }
    },
  },
  {
    name: 'capture-preview',
    run: async (p) => {
      await toSession(p)
      await capture(p)
      await expect(p.getByText('1 pairs captured')).toBeVisible()
      await p.getByRole('button', { name: 'Open sample 1' }).click()
      await expect(p.getByRole('tab', { name: 'Side by side' })).toBeVisible()
      await p.getByRole('tab', { name: 'Side by side' }).click()
    },
  },
  {
    name: 'capture-timeout',
    scenario: 'capture-timeout',
    run: async (p, s) => {
      await toSession(p, s)
      await capture(p)
      await expect(p.getByRole('alert')).toBeVisible()
    },
  },
  {
    name: 'capture-qc-failed',
    scenario: 'capture-qc-fail',
    run: async (p, s) => {
      await toSession(p, s)
      await capture(p)
      await expect(p.getByRole('alert')).toBeVisible()
    },
  },
  {
    name: 'capture-discard-confirm',
    run: async (p) => {
      await toSession(p)
      await capture(p)
      await expect(p.getByText('1 pairs captured')).toBeVisible()
      await p.getByRole('button', { name: 'Back' }).click()
      await expect(p.getByText('Discard this session?')).toBeVisible()
    },
  },
  {
    name: 'submit-progress',
    mockOnly: true,
    run: async (p) => {
      await toSession(p)
      await capture(p)
      await expect(p.getByText('1 pairs captured')).toBeVisible()
      await p.getByRole('button', { name: 'Submit for Analysis →' }).click()
      await expect(p.getByText('Submitting for Analysis')).toBeVisible()
    },
  },
  {
    name: 'submit-failed',
    scenario: 'submit-fail',
    run: async (p, s) => {
      await toSession(p, s)
      await capture(p)
      await expect(p.getByText('1 pairs captured')).toBeVisible()
      await p.getByRole('button', { name: 'Submit for Analysis →' }).click()
      await expect(p.getByRole('alert')).toBeVisible()
    },
  },
  {
    name: 'submit-done',
    run: async (p) => {
      await toSession(p)
      await capture(p)
      await expect(p.getByText('1 pairs captured')).toBeVisible()
      await p.getByRole('button', { name: 'Submit for Analysis →' }).click()
      await expect(p.getByText('Saved and queued for sync')).toBeVisible({ timeout: 10_000 })
    },
  },
  {
    name: 'training-idle',
    run: async (p) => {
      await open(p, '/training')
      await expect(p.getByText('Last capture: —')).toBeVisible()
    },
  },
  {
    name: 'training-capturing',
    mockOnly: true,
    run: async (p) => {
      await open(p, '/training')
      await p.getByRole('button', { name: 'Capture Pair' }).click()
      await expect(p.getByText('Capturing…').first()).toBeVisible()
    },
  },
  {
    name: 'training-captured',
    run: async (p) => {
      await open(p, '/training')
      await p.getByRole('button', { name: 'Capture Pair' }).click()
      await expect(p.getByText('Last capture: —')).toHaveCount(0)
    },
  },
  {
    name: 'training-error',
    scenario: 'training-fail',
    run: async (p, s) => {
      await open(p, '/training', s)
      await p.getByRole('button', { name: 'Capture Pair' }).click()
      await expect(p.getByRole('alert')).toBeVisible()
    },
  },
]
