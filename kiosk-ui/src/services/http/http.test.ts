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
  it('sends the session sample ID in the create request', async () => {
    fetchMock.mockResolvedValue(json(201, { id: 's1' }))
    await createHttpServices().sessions.create({ operatorName: null, name: 'Batch', variety: null, sampleId: '5a3b1e00-0000-4000-8000-000000000001' })
    expect(fetchMock.mock.calls[0][1]).toMatchObject({
      method: 'POST',
      body: JSON.stringify({ operatorName: null, name: 'Batch', variety: null, sampleId: '5a3b1e00-0000-4000-8000-000000000001' }),
    })
  })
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
    expect(fetchMock.mock.calls.length).toBe(calls)
    expect(onPress).toHaveBeenCalledTimes(1)
  })

  it('starts a fresh baseline when a screen resubscribes inside one interval', async () => {
    vi.useFakeTimers()
    let presses = 2 // a fake press list, answered by cursor like the edge route
    fetchMock.mockImplementation(async (url) => {
      const after = Number(new URL(String(url), 'http://kiosk').searchParams.get('after'))
      const from = after > presses ? 0 : after
      return json(200, { events: Array.from({ length: presses - from }, (_, i) => ({ id: from + i + 1 })), cursor: presses })
    })
    const onButtonPress = pollButton(300)
    const first = vi.fn()
    const offFirst = onButtonPress(first)
    await vi.advanceTimersByTimeAsync(10) // baseline poll: cursor 2
    offFirst()
    presses = 3 // pressed while no capture screen listens
    const second = vi.fn()
    onButtonPress(second) // well inside the old loop's 300 ms sleep
    await vi.advanceTimersByTimeAsync(1_000)
    expect(first).not.toHaveBeenCalled()
    expect(second).not.toHaveBeenCalled()
    expect(fetchMock.mock.calls.map((c) => c[0]).filter((u) => u === '/local/capture/button-events?after=0')).toHaveLength(2)
    presses = 4
    await vi.advanceTimersByTimeAsync(300)
    expect(second).toHaveBeenCalledTimes(1)
  })

  it('drops a poll that was in flight when the last listener left', async () => {
    vi.useFakeTimers()
    let release: (r: Response) => void = () => {}
    fetchMock.mockResolvedValueOnce(json(200, { events: [], cursor: 2 }))
    fetchMock.mockImplementationOnce(() => new Promise<Response>((r) => (release = r)))
    fetchMock.mockResolvedValue(json(200, { events: [{ id: 3 }], cursor: 3 }))
    const onButtonPress = pollButton(100)
    const first = vi.fn()
    const off = onButtonPress(first)
    await vi.advanceTimersByTimeAsync(150) // baseline done, second poll pending
    off()
    const second = vi.fn()
    onButtonPress(second) // new baseline poll answers cursor 3
    release(json(200, { events: [{ id: 3 }], cursor: 3 })) // the old loop's late answer
    await vi.advanceTimersByTimeAsync(50)
    expect(first).not.toHaveBeenCalled()
    expect(second).not.toHaveBeenCalled()
  })
})
