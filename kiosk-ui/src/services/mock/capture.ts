import { ServiceError, type CapturePair, type EdgeServices } from '../types'
import { DELAYS, delay } from './fixtures'
import { syntheticImage } from './images'
import { oneShot, type Scenario } from './scenario'
import { activeSession } from './sessions'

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
    async capturePair() {
      await delay(DELAYS.capture)
      if (timeout()) throw new ServiceError('capture_timeout')
      if (qc()) throw new ServiceError('capture_qc_failed')
      // The mock attaches the pair to the active session, like the device would.
      const session = activeSession()
      const pair = makePair((session?.pairs.length ?? 0) + 1)
      session?.pairs.push(pair)
      return structuredClone(pair)
    },
    onButtonPress(cb) {
      listeners.add(cb)
      return () => listeners.delete(cb)
    },
  }
}
