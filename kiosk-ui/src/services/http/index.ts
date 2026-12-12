import type { CapturePair, Device, EdgeConfig, EdgeServices, Region, Session, SyncStatus } from '../types'
import { getTheme, setTheme } from '../theme'
import { request, seg } from './client'

type TrainingStats = Awaited<ReturnType<EdgeServices['training']['stats']>>

/**
 * Physical-button presses by polling `GET /local/capture/button-events` while anyone listens.
 * Polling, not SSE: the route is in the accepted v0.1.0 contract (SSE would need a revision), and one
 * small GET on loopback every few hundred ms costs nothing next to a capture. The first poll only
 * records the cursor, so presses from before the screen opened never start a capture.
 */
export function pollButton(intervalMs = 300): EdgeServices['capture']['onButtonPress'] {
  const listeners = new Set<() => void>()
  let running = false
  let cursor: number | null = null
  const loop = async () => {
    while (listeners.size) {
      try {
        const r = await request<{ events: unknown[]; cursor: number }>('GET', `/local/capture/button-events?after=${cursor ?? 0}`)
        // Several presses inside one interval are one capture request; the store ignores presses while busy anyway.
        if (cursor !== null && r.events.length) listeners.forEach((l) => l())
        cursor = r.cursor
      } catch {
        // The service is restarting or busy: try again on the next tick.
      }
      await new Promise((r) => setTimeout(r, intervalMs))
    }
    running = false
    cursor = null
  }
  return (cb) => {
    listeners.add(cb)
    if (!running) {
      running = true
      void loop()
    }
    return () => void listeners.delete(cb)
  }
}

export function createHttpServices(): EdgeServices {
  return {
    device: {
      getRegistration: async () => (await request<{ device: Device | null }>('GET', '/local/device/registration')).device,
      listRegions: () => request<Region[]>('GET', '/local/regions'),
      register: (regionId) => request<Device>('POST', '/local/device/register', { regionId }),
      claim: (deviceId) => request<Device>('POST', '/local/device/claim', { deviceId }),
      reset: () => request<void>('DELETE', '/local/device/registration'),
    },
    capture: {
      capturePair: (sessionId, replacePairId) => request<CapturePair>('POST', `/local/sessions/${seg(sessionId)}/pairs`, replacePairId ? { replacePairId } : undefined),
      onButtonPress: pollButton(),
    },
    sessions: {
      create: (input) => request<Session>('POST', '/local/sessions', input),
      deletePair: (sessionId, pairId) => request<Session>('DELETE', `/local/sessions/${seg(sessionId)}/pairs/${seg(pairId)}`),
      discard: (sessionId) => request<void>('DELETE', `/local/sessions/${seg(sessionId)}`),
    },
    submission: {
      // The service answers once the rows are queued: report `saving` before the call and `queued` after it.
      async submit(sessionId, onStep) {
        onStep('saving')
        const { queuedPairs } = await request<{ queuedPairs: number }>('POST', `/local/sessions/${seg(sessionId)}/submit`)
        onStep('queued')
        return { queuedPairs }
      },
    },
    training: {
      capturePair: () => request<CapturePair>('POST', '/local/training/pairs'),
      stats: () => request<TrainingStats>('GET', '/local/training/stats'),
    },
    settings: {
      getTheme,
      setTheme,
      getConfig: () => request<EdgeConfig>('GET', '/local/settings/config'),
      saveConfig: (c) => request<void>('PATCH', '/local/settings/config', c),
      localStats: () => request<{ pairsOnDisk: number }>('GET', '/local/settings/local-stats'),
    },
    sync: { status: () => request<SyncStatus>('GET', '/local/sync/status') },
  }
}
