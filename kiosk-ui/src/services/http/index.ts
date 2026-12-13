import type { CapturePair, DataSource, Device, EdgeConfig, EdgeServices, Region, Session, SyncStatus } from '../types'
import { getTheme, setTheme } from '../theme'
import { request, seg } from './client'

type ButtonEvents = { events: unknown[]; cursor: number }
type TrainingStats = Awaited<ReturnType<EdgeServices['training']['stats']>>

/**
 * Physical-button presses by polling `GET /local/capture/button-events` while anyone listens.
 * Polling, not SSE: the route is in the accepted v0.1.0 contract (SSE would need a revision), and one
 * small GET on loopback every few hundred ms costs nothing next to a capture. The first poll only
 * records the cursor, so presses from before the screen opened never start a capture.
 */
export function pollButton(intervalMs = 300): EdgeServices['capture']['onButtonPress'] {
  const listeners = new Set<() => void>()
  // Bumped when the last listener leaves: the old loop and any poll still in flight stop at once,
  // and the next subscriber starts a new loop with a fresh baseline, so a press made while no
  // capture screen was open never captures.
  let run = 0
  const loop = async (id: number) => {
    let cursor: number | null = null
    while (id === run) {
      try {
        const r: ButtonEvents = await request<ButtonEvents>('GET', `/local/capture/button-events?after=${cursor ?? 0}`)
        if (id !== run) return
        // Several presses inside one interval are one capture request; the store ignores presses while busy anyway.
        if (cursor !== null && r.events.length) listeners.forEach((l) => l())
        cursor = r.cursor
      } catch {
        // The service is restarting or busy: try again on the next tick.
      }
      await new Promise((r) => setTimeout(r, intervalMs))
    }
  }
  return (cb) => {
    const first = listeners.size === 0
    listeners.add(cb)
    if (first) void loop(run)
    return () => {
      if (listeners.delete(cb) && listeners.size === 0) run += 1
    }
  }
}

export function createHttpServices(): EdgeServices {
  return {
    health: {
      dataSource: async () => (await request<{ dataSource: DataSource }>('GET', '/local/health')).dataSource,
    },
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
