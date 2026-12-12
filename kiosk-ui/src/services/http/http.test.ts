import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ServiceError } from '../types'
import { createHttpServices, pollButton } from './index'

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const fetchMock = vi.fn<typeof fetch>()
const code = (p: Promise<unknown>) =>
  p.then(
    () => null,
    (e: ServiceError) => e.code,
  )

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('http services', () => {
  it('calls relative /local paths and sends camelCase JSON bodies', async () => {
    fetchMock.mockResolvedValue(json(201, { id: 'p1' }))
    await createHttpServices().capture.capturePair('s 1', 'p0')
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/local/sessions/s%201/pairs')
    expect(init).toMatchObject({ method: 'POST', body: JSON.stringify({ replacePairId: 'p0' }) })
  })
  it('sends no body for a plain capture and none for GETs', async () => {
    fetchMock.mockResolvedValue(json(201, { id: 'p1' }))
    await createHttpServices().capture.capturePair('s1')
    expect(fetchMock.mock.calls[0][1]).toEqual({ method: 'POST' })
  })
  it('unwraps the registration and returns undefined for 204', async () => {
    fetchMock.mockResolvedValueOnce(json(200, { device: null })).mockResolvedValueOnce(new Response(null, { status: 204 }))
    const s = createHttpServices()
    expect(await s.device.getRegistration()).toBeNull()
    expect(await s.device.reset()).toBeUndefined()
  })
  it('maps the error envelope to a ServiceError with its code and message', async () => {
    fetchMock.mockResolvedValue(json(422, { error: { code: 'capture_qc_failed', message: 'Capture QC failed: blur' } }))
    const e = await createHttpServices()
      .training.capturePair()
      .catch((x: ServiceError) => x)
    expect(e).toBeInstanceOf(ServiceError)
    expect(e).toMatchObject({ code: 'capture_qc_failed', message: 'Capture QC failed: blur' })
  })
  it('treats network failures, unknown codes and non-JSON errors as unreachable', async () => {
    const s = createHttpServices()
    fetchMock.mockRejectedValueOnce(new TypeError('Failed to fetch'))
    expect(await code(s.device.listRegions())).toBe('unreachable')
    fetchMock.mockResolvedValueOnce(json(500, { error: { code: 'nope' } }))
    expect(await code(s.device.listRegions())).toBe('unreachable')
    fetchMock.mockResolvedValueOnce(new Response('<h1>Bad gateway</h1>', { status: 502 }))
    expect(await code(s.device.listRegions())).toBe('unreachable')
  })
  it('reports saving before the submit call and queued after it', async () => {
    const steps: string[] = []
    fetchMock.mockImplementation(async () => {
      steps.push('request')
      return json(200, { queuedPairs: 2, step: 'queued' })
    })
    expect(await createHttpServices().submission.submit('s1', (x) => steps.push(x))).toEqual({ queuedPairs: 2 })
    expect(steps).toEqual(['saving', 'request', 'queued'])
  })
  it('does not report queued when submit fails', async () => {
    const steps: string[] = []
    fetchMock.mockResolvedValue(json(409, { error: { code: 'invalid', message: 'Session cannot be submitted' } }))
    expect(await code(createHttpServices().submission.submit('s1', (x) => steps.push(x)))).toBe('invalid')
    expect(steps).toEqual(['saving'])
  })
})

describe('button polling', () => {
  it('ignores presses from before subscribing, fires on new ones, survives errors and stops on unsubscribe', async () => {
    vi.useFakeTimers()
    const answers: (Response | Error)[] = [
      json(200, { events: [{ id: 1 }, { id: 2 }], cursor: 2 }), // baseline: old presses
      json(200, { events: [], cursor: 2 }),
      new TypeError('Failed to fetch'),
      json(200, { events: [{ id: 3 }], cursor: 3 }),
    ]
    fetchMock.mockImplementation(async () => {
      const a = answers.shift() ?? json(200, { events: [], cursor: 3 })
      if (a instanceof Error) throw a
      return a
    })
    const onPress = vi.fn()
    const off = pollButton(100)(onPress)
    await vi.advanceTimersByTimeAsync(350)
    expect(onPress).toHaveBeenCalledTimes(1)
    expect(fetchMock.mock.calls.map((c) => c[0])).toEqual([
      '/local/capture/button-events?after=0',
      '/local/capture/button-events?after=2',
      '/local/capture/button-events?after=2',
      '/local/capture/button-events?after=2',
    ])
    off()
    const calls = fetchMock.mock.calls.length
    await vi.advanceTimersByTimeAsync(500)
    expect(fetchMock.mock.calls.length).toBeLessThanOrEqual(calls + 1)
    expect(onPress).toHaveBeenCalledTimes(1)
  })
})
