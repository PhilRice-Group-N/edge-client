import { beforeEach, describe, expect, it, vi } from 'vitest'
import { DELAYS } from '@/services/mock/fixtures'

async function freshStore(query = '') {
  vi.resetModules()
  window.history.pushState({}, '', `/${query}`)
  const { DELAYS: d } = await import('@/services/mock/fixtures')
  Object.assign(d, { regions: 0, register: 0, capture: 0, submitStep: 0 })
  return (await import('./kiosk')).useKiosk
}

beforeEach(() => {
  localStorage.clear()
  Object.assign(DELAYS, { regions: 0, register: 0, capture: 0, submitStep: 0 })
})

describe('kiosk store', () => {
  it('passes an entered sample ID and sends null when empty', async () => {
    const store = await freshStore()
    const { services } = await import('@/services')
    const create = vi.spyOn(services.sessions, 'create')
    const sampleId = '5a3b1e00-0000-4000-8000-000000000001'
    await store.getState().startSession({ name: 'With sample', variety: null, sampleId })
    expect(create).toHaveBeenCalledWith(expect.objectContaining({ sampleId }))
    await store.getState().startSession({ name: 'Without sample', variety: null, sampleId: null })
    expect(create).toHaveBeenLastCalledWith(expect.objectContaining({ sampleId: null }))
  })
  it('runs the session lifecycle: start, capture, delete, submit', async () => {
    const store = await freshStore()
    const k = store.getState()
    k.setOperator('  Juan  ')
    expect(store.getState().operatorName).toBe('Juan')
    const session = await k.startSession({ name: 'Batch A', variety: null })
    expect(session.operatorName).toBe('Juan')
    await store.getState().capturePair()
    await store.getState().capturePair()
    await store.getState().capturePair()
    expect(store.getState().session?.pairs).toHaveLength(3)
    await store.getState().deletePair(store.getState().session!.pairs[1].id)
    expect(store.getState().session?.pairs.map((p) => p.index)).toEqual([1, 2])
    const seen: (string | null)[] = []
    const unsub = store.subscribe((s) => seen.push(s.submit.step))
    expect(await store.getState().submitSession()).toBe(true)
    unsub()
    expect(seen).toContain('saving')
    expect(store.getState().submit).toMatchObject({ step: 'queued', queuedPairs: 2, status: 'idle' })
    store.getState().discardSession()
    expect(store.getState().session).toBeNull()
  })

  it('binds a pending capture to its originating session', async () => {
    const store = await freshStore()
    await store.getState().startSession({ name: 'Session A', variety: null })
    const pendingA = store.getState().capturePair()
    await store.getState().startSession({ name: 'Session B', variety: null })
    await pendingA
    await store.getState().capturePair()
    const pairs = store.getState().session?.pairs ?? []
    expect(pairs).toHaveLength(1)
    expect(pairs[0].index).toBe(1)
    expect(await store.getState().submitSession()).toBe(true)
    expect(store.getState().submit.queuedPairs).toBe(1)
  })

  it('abandonSession removes pairs from localStats while discardSession preserves submitted pairs', async () => {
    const store = await freshStore()
    await store.getState().loadSettings()
    const baseline = store.getState().pairsOnDisk

    await store.getState().startSession({ name: 'Abandoned', variety: null })
    await store.getState().capturePair()
    await store.getState().abandonSession()
    await store.getState().loadSettings()
    expect(store.getState().pairsOnDisk).toBe(baseline)

    await store.getState().startSession({ name: 'Submitted', variety: null })
    await store.getState().capturePair()
    await store.getState().capturePair()
    expect(await store.getState().submitSession()).toBe(true)
    store.getState().discardSession()
    await store.getState().loadSettings()
    expect(store.getState().pairsOnDisk).toBe(baseline + 2)
  })

  it('records a capture error then recovers on retry', async () => {
    const store = await freshStore('?scenario=capture-qc-fail')
    await store.getState().startSession({ name: 'A', variety: null })
    await store.getState().capturePair()
    expect(store.getState().capture).toMatchObject({ status: 'error', error: 'capture_qc_failed' })
    await store.getState().capturePair()
    expect(store.getState().capture.status).toBe('idle')
    expect(store.getState().session?.pairs).toHaveLength(1)
  })

  it('recaptures a pair in place and preserves original pair on capture-qc-fail', async () => {
    const store = await freshStore()
    const { services } = await import('@/services')
    const { createCapture } = await import('@/services/mock/capture')
    const { parseScenario } = await import('@/services/mock/scenario')

    await store.getState().startSession({ name: 'Recapture Batch', variety: null })
    await store.getState().capturePair()
    await store.getState().capturePair()
    const firstId = store.getState().session!.pairs[0].id
    const secondId = store.getState().session!.pairs[1].id

    const replacedId = await store.getState().recapturePair(firstId)
    expect(replacedId).not.toBeNull()
    expect(replacedId).not.toBe(firstId)
    expect(store.getState().session?.pairs).toHaveLength(2)
    expect(store.getState().session?.pairs.map((p) => ({ id: p.id, index: p.index }))).toEqual([
      { id: replacedId, index: 1 },
      { id: secondId, index: 2 },
    ])

    services.capture = createCapture(parseScenario('?scenario=capture-qc-fail'))
    expect(await store.getState().recapturePair(replacedId!)).toBeNull()
    expect(store.getState().capture).toMatchObject({ status: 'error', error: 'capture_qc_failed' })
    expect(store.getState().session?.pairs[0].id).toBe(replacedId)

    const retriedId = await store.getState().recapturePair(replacedId!)
    expect(retriedId).not.toBeNull()
    expect(retriedId).not.toBe(replacedId)
    expect(store.getState().capture.status).toBe('idle')
    expect(store.getState().session?.pairs[0]).toMatchObject({ id: retriedId, index: 1 })
  })

  it('preserves busy state across dismissCaptureError and blocks submission during capture or recapture', async () => {
    const store = await freshStore()
    await store.getState().startSession({ name: 'Busy Guard Batch', variety: null })
    await store.getState().capturePair()
    const firstId = store.getState().session!.pairs[0].id

    const pendingCapture = store.getState().capturePair()
    expect(store.getState().capture.status).toBe('busy')
    store.getState().dismissCaptureError()
    expect(store.getState().capture.status).toBe('busy')
    expect(await store.getState().submitSession()).toBe(false)
    expect(store.getState().submit).toMatchObject({ status: 'idle', step: null, queuedPairs: 0 })
    await pendingCapture
    expect(store.getState().session?.pairs).toHaveLength(2)

    const pendingRecapture = store.getState().recapturePair(firstId)
    expect(store.getState().capture.status).toBe('busy')
    expect(await store.getState().submitSession()).toBe(false)
    await pendingRecapture

    const pendingSubmit = store.getState().submitSession()
    expect(store.getState().submit.status).toBe('busy')
    await store.getState().capturePair()
    expect(await store.getState().recapturePair(store.getState().session!.pairs[0].id)).toBeNull()
    expect(await pendingSubmit).toBe(true)
    expect(store.getState().session?.pairs).toHaveLength(2)
    expect(store.getState().submit.queuedPairs).toBe(2)
  })

  it('deletePair returns false and leaves pairs unchanged on delete-fail, then returns true on retry', async () => {
    const store = await freshStore('?scenario=delete-fail')
    await store.getState().startSession({ name: 'Delete Fail Batch', variety: null })
    await store.getState().capturePair()
    const pairId = store.getState().session!.pairs[0].id

    expect(await store.getState().deletePair(pairId)).toBe(false)
    expect(store.getState().session?.pairs).toHaveLength(1)
    expect(store.getState().session?.pairs[0].id).toBe(pairId)

    expect(await store.getState().deletePair(pairId)).toBe(true)
    expect(store.getState().session?.pairs).toHaveLength(0)
  })

  it('submit failure sets error, retry succeeds', async () => {
    const store = await freshStore('?scenario=submit-fail')
    await store.getState().startSession({ name: 'A', variety: null })
    await store.getState().capturePair()
    expect(await store.getState().submitSession()).toBe(false)
    expect(store.getState().submit.error).toBe('submit_failed')
    expect(await store.getState().submitSession()).toBe(true)
  })

  it('registers a device, then resets', async () => {
    const store = await freshStore('?fresh=1')
    await store.getState().boot()
    expect(store.getState().device).toBeNull()
    expect(await store.getState().register('region-1')).toBe(true)
    expect(store.getState().device?.name).toBe('Demo Pi (mock)')
    await store.getState().resetDevice()
    expect(store.getState().device).toBeNull()
  })

  it('loadRegions sets error on regions-offline then ready with 17 regions on retry', async () => {
    const store = await freshStore('?scenario=regions-offline')
    await store.getState().loadRegions()
    expect(store.getState().regionsStatus).toBe('error')
    expect(store.getState().regionsError).toBe('unreachable')
    expect(store.getState().regions).toHaveLength(0)

    await store.getState().loadRegions()
    expect(store.getState().regionsStatus).toBe('ready')
    expect(store.getState().regionsError).toBeNull()
    expect(store.getState().regions).toHaveLength(17)
  })

  it('boot recovers with device null when saved registration is corrupt or getRegistration rejects', async () => {
    localStorage.setItem('gv.device', '{bad')
    localStorage.setItem('gv.theme', 'light')
    const store = await freshStore()
    await store.getState().boot()
    expect(store.getState().booted).toBe(true)
    expect(store.getState().device).toBeNull()
    expect(store.getState().theme).toBe('light')
    expect(localStorage.getItem('gv.device')).toBeNull()
    expect(localStorage.getItem('gv.theme')).toBe('light')

    const { services } = await import('@/services')
    vi.spyOn(services.device, 'getRegistration').mockRejectedValueOnce(new Error('boom'))
    await store.getState().boot()
    expect(store.getState().booted).toBe(true)
    expect(store.getState().device).toBeNull()
  })

  it('save failure then success updates configSave', async () => {
    const store = await freshStore('?scenario=save-fail')
    await store.getState().saveConfig({ apiBaseUrl: 'http://a' })
    expect(store.getState().configSave.status).toBe('failed')
    await store.getState().saveConfig({ apiBaseUrl: 'http://a' })
    expect(store.getState().configSave.status).toBe('saved')
  })
})
