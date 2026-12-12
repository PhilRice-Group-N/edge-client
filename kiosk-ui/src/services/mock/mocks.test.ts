import { beforeEach, describe, expect, it, vi } from 'vitest'
import { isUuid } from '@/lib'
import { readRegistration } from './device'
import { createMockServices } from './index'
import { parseScenario } from './scenario'
import { DELAYS, DEMO_DEVICE_ID } from './fixtures'
import { ServiceError } from '../types'

const make = (q = '') => createMockServices(parseScenario(q))
const code = async (p: Promise<unknown>) =>
  p.then(
    () => null,
    (e: ServiceError) => e.code,
  )

beforeEach(() => {
  localStorage.clear()
  Object.assign(DELAYS, { regions: 0, register: 0, capture: 0, submitStep: 0 })
})

describe('device', () => {
  it('lists 17 regions, registers and persists registration', async () => {
    const s = make()
    expect(await s.device.getRegistration()).toBeNull()
    expect(await s.device.listRegions()).toHaveLength(17)
    const d = await s.device.register('region-3')
    expect(d.id).toBe(DEMO_DEVICE_ID)
    expect(await s.device.getRegistration()).toEqual(d)
    await s.device.reset()
    expect(await s.device.getRegistration()).toBeNull()
  })
  it('regions-offline fails once on listRegions then returns 17 regions', async () => {
    const s = make('?scenario=regions-offline')
    expect(await code(s.device.listRegions())).toBe('unreachable')
    expect(await s.device.listRegions()).toHaveLength(17)
  })
  it('register-offline fails once then succeeds for both register and claim', async () => {
    const s = make('?scenario=register-offline')
    expect(await code(s.device.register('region-1'))).toBe('unreachable')
    expect((await s.device.register('region-1')).name).toBe('Demo Pi (mock)')
    expect(await code(s.device.claim('3f2504e0-4f89-11d3-9a0c-0305e82c3301'))).toBe('unreachable')
    expect((await s.device.claim('3f2504e0-4f89-11d3-9a0c-0305e82c3301')).id).toBe('3f2504e0-4f89-11d3-9a0c-0305e82c3301')
  })
  it('claim validates UUID and honours claim-not-found', async () => {
    expect(isUuid('3f2504e0-4f89-11d3-9a0c-0305e82c3301')).toBe(true)
    expect(isUuid('nope')).toBe(false)
    expect(await code(make().device.claim('nope'))).toBe('invalid')
    expect((await make().device.claim('3f2504e0-4f89-11d3-9a0c-0305e82c3301')).id).toBe('3f2504e0-4f89-11d3-9a0c-0305e82c3301')
    expect(await code(make('?scenario=claim-not-found').device.claim('3f2504e0-4f89-11d3-9a0c-0305e82c3301'))).toBe('not_found')
  })
  it('fresh=1 clears a stored registration', async () => {
    await make().device.register('region-1')
    expect(await make('?fresh=1').device.getRegistration()).toBeNull()
  })
  it('readRegistration handles malformed JSON, invalid shapes, valid data, and storage errors', () => {
    localStorage.setItem('gv.device', '{bad')
    localStorage.setItem('gv.theme', 'light')
    expect(readRegistration()).toBeNull()
    expect(localStorage.getItem('gv.device')).toBeNull()
    expect(localStorage.getItem('gv.theme')).toBe('light')

    localStorage.setItem('gv.device', JSON.stringify({ id: 42 }))
    expect(readRegistration()).toBeNull()
    expect(localStorage.getItem('gv.device')).toBeNull()
    expect(localStorage.getItem('gv.theme')).toBe('light')

    const valid = { id: DEMO_DEVICE_ID, name: 'Demo Pi (mock)', regionId: 'region-1', mode: 'production' as const }
    localStorage.setItem('gv.device', JSON.stringify(valid))
    expect(readRegistration()).toEqual(valid)
    expect(localStorage.getItem('gv.device')).toBe(JSON.stringify(valid))

    const spy = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('storage unavailable')
    })
    try {
      expect(readRegistration()).toBeNull()
      expect(make().settings.getTheme()).toBe('dark')
    } finally {
      spy.mockRestore()
    }
  })
})

describe('capture and sessions', () => {
  it('captures synthetic pairs into the active session and deletes one', async () => {
    const s = make()
    const session = await s.sessions.create({ operatorName: null, name: 'A', variety: 'Sinandomeng' })
    expect(session.storageLabel).toMatch(/^Sinandomeng_\d{8}_\d{6}$/)
    const p1 = await s.capture.capturePair(session.id)
    await s.capture.capturePair(session.id)
    expect(p1.source).toBe('synthetic')
    expect(p1.rgbUrl).toContain('SYNTHETIC')
    const after = await s.sessions.deletePair(session.id, p1.id)
    expect(after.pairs.map((p) => p.index)).toEqual([1])
  })
  it('sanitizes the storage label like the edge service', async () => {
    const session = await make().sessions.create({ operatorName: null, name: 'A', variety: 'NSIC Rc 222/ä' })
    expect(session.storageLabel).toMatch(/^NSIC-Rc-222--_\d{8}_\d{6}$/)
  })
  it('refuses a capture for an unknown session', async () => {
    expect(await code(make().capture.capturePair('nope'))).toBe('not_found')
  })
  it('rejects an empty session name', async () => {
    expect(await code(make().sessions.create({ operatorName: null, name: '  ', variety: null }))).toBe('invalid')
  })
  it('session-start-fail fails once on create then succeeds', async () => {
    const s = make('?scenario=session-start-fail')
    expect(await code(s.sessions.create({ operatorName: null, name: 'Batch A', variety: 'NSIC Rc 222' }))).toBe('unreachable')
    const session = await s.sessions.create({ operatorName: null, name: 'Batch A', variety: 'NSIC Rc 222' })
    expect(session.name).toBe('Batch A')
    expect(session.variety).toBe('NSIC Rc 222')
  })
  it('delete-fail fails once on deletePair then removes the pair', async () => {
    const s = make('?scenario=delete-fail')
    const session = await s.sessions.create({ operatorName: null, name: 'A', variety: null })
    const p1 = await s.capture.capturePair(session.id)
    expect(await code(s.sessions.deletePair(session.id, p1.id))).toBe('unreachable')
    const after = await s.sessions.deletePair(session.id, p1.id)
    expect(after.pairs).toHaveLength(0)
  })
  it('capture-timeout and capture-qc-fail each fire once', async () => {
    const s = make('?scenario=capture-timeout,capture-qc-fail')
    const session = await s.sessions.create({ operatorName: null, name: 'A', variety: null })
    expect(await code(s.capture.capturePair(session.id))).toBe('capture_timeout')
    expect(await code(s.capture.capturePair(session.id))).toBe('capture_qc_failed')
    expect((await s.capture.capturePair(session.id)).index).toBe(1)
  })
  it('button press notifies listeners until unsubscribed', async () => {
    const { pressButton } = await import('./capture')
    const s = make()
    let n = 0
    const off = s.capture.onButtonPress(() => n++)
    pressButton()
    off()
    pressButton()
    expect(n).toBe(1)
  })
})

describe('submission, training, settings', () => {
  it('submits through saving then queued; submit-fail fires once', async () => {
    const s = make('?scenario=submit-fail')
    const session = await s.sessions.create({ operatorName: null, name: 'A', variety: null })
    await s.capture.capturePair(session.id)
    expect(await code(s.submission.submit(session.id, () => {}))).toBe('submit_failed')
    const steps: string[] = []
    expect(await s.submission.submit(session.id, (x) => steps.push(x))).toEqual({ queuedPairs: 1 })
    expect(steps).toEqual(['saving', 'queued'])
  })
  it('submission refuses while capture or recapture is in flight and locks submitted pairs', async () => {
    const s = make()
    const session = await s.sessions.create({ operatorName: null, name: 'Locked', variety: null })
    const p1 = await s.capture.capturePair(session.id)

    const pendingCapture = s.capture.capturePair(session.id)
    const captureSteps: string[] = []
    expect(await code(s.submission.submit(session.id, (x) => captureSteps.push(x)))).toBe('invalid')
    expect(captureSteps).toEqual([])
    await pendingCapture

    const pendingRecapture = s.capture.capturePair(session.id, p1.id)
    const recaptureSteps: string[] = []
    expect(await code(s.submission.submit(session.id, (x) => recaptureSteps.push(x)))).toBe('invalid')
    expect(recaptureSteps).toEqual([])
    await pendingRecapture

    const pendingSubmit = s.submission.submit(session.id, () => {})
    expect(await code(s.capture.capturePair(session.id))).toBe('invalid')
    expect(await pendingSubmit).toEqual({ queuedPairs: 2 })
    expect(await code(s.capture.capturePair(session.id))).toBe('invalid')
  })
  it('training counts captures; training-fail fires once', async () => {
    const s = make('?scenario=training-fail')
    expect(await code(s.training.capturePair())).toBe('capture_timeout')
    await s.training.capturePair()
    const st = await s.training.stats()
    expect(st.captured).toBe(1)
    expect(st.savedForExport).toBe(1)
    expect(st.last).not.toBeNull()
  })
  it('theme persists; config saves; save-fail fires once', async () => {
    const s = make('?scenario=save-fail')
    expect(s.settings.getTheme()).toBe('dark')
    s.settings.setTheme('light')
    expect(make().settings.getTheme()).toBe('light')
    expect(await code(s.settings.saveConfig({ apiBaseUrl: 'http://x' }))).toBe('save_failed')
    await s.settings.saveConfig({ apiBaseUrl: 'http://x' })
    const c = await s.settings.getConfig()
    expect(c.apiBaseUrl).toBe('http://x')
    expect(c.deviceSecretSet).toBe(true)
  })
  it('sync status counts held pairs, then queued ones after submit', async () => {
    const s = make()
    const session = await s.sessions.create({ operatorName: null, name: 'Q', variety: null })
    await s.capture.capturePair(session.id)
    const before = (await s.sync.status()).counts
    await s.submission.submit(session.id, () => {})
    const after = (await s.sync.status()).counts
    expect(after.queued - before.queued).toBe(1)
    expect(before.held - after.held).toBe(1)
  })
  it('settings getConfig reflects the claimed device ID', async () => {
    const s = make()
    const claimedId = '3f2504e0-4f89-11d3-9a0c-0305e82c3301'
    await s.device.claim(claimedId)
    expect((await s.settings.getConfig()).deviceId).toBe(claimedId)
  })
})
