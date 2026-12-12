import { ServiceError, type CapturePair, type EdgeServices } from '../types'
import { DELAYS, delay } from './fixtures'
import { syntheticImage } from './images'
import { oneShot, type Scenario } from './scenario'
import { beginSessionCapture, isSessionLocked, sessionStore } from './sessions'

let counter = 0

export function makePair(index: number): CapturePair {
  counter += 1
  return { id: `pair-${counter}`, index, capturedAt: new Date().toISOString(), rgbUrl: syntheticImage(counter, 'rgb'), nirUrl: syntheticImage(counter, 'nir'), source: 'synthetic' }
}

const listeners = new Set<() => void>()
/** Dev-only: simulates the physical button. */
export function pressButton() {
  listeners.forEach((l) => l())
}

export function createCapture(sc: Scenario): EdgeServices['capture'] {
  const timeout = oneShot(sc, 'capture-timeout')
  const qc = oneShot(sc, 'capture-qc-fail')
  return {
    async capturePair(sessionId: string, replacePairId?: string) {
      if (!sessionStore.has(sessionId)) throw new ServiceError('not_found')
      if (isSessionLocked(sessionId)) throw new ServiceError('invalid')
      const endCapture = beginSessionCapture(sessionId)
      try {
        await delay(DELAYS.capture)
        if (timeout()) throw new ServiceError('capture_timeout')
        if (qc()) throw new ServiceError('capture_qc_failed')
        // Attach or replace the pair only if the session still exists and is not locked by submission.
        const session = isSessionLocked(sessionId) ? undefined : sessionStore.get(sessionId)
        if (session && replacePairId) {
          const idx = session.pairs.findIndex((p) => p.id === replacePairId)
          if (idx !== -1) {
            const pair = makePair(session.pairs[idx].index)
            session.pairs[idx] = pair
            return structuredClone(pair)
          }
        }
        const pair = makePair((session?.pairs.length ?? 0) + 1)
        session?.pairs.push(pair)
        return structuredClone(pair)
      } finally {
        endCapture()
      }
    },
    onButtonPress(cb) {
      listeners.add(cb)
      return () => listeners.delete(cb)
    },
  }
}
