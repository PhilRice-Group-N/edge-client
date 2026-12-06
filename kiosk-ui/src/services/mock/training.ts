import { ServiceError, type EdgeServices } from '../types'
import { DELAYS, delay } from './fixtures'
import { makePair } from './capture'
import { oneShot, type Scenario } from './scenario'

export function createTraining(sc: Scenario): EdgeServices['training'] {
  const fail = oneShot(sc, 'training-fail')
  let captured = 0
  let last: string | null = null
  return {
    async capturePair() {
      await delay(DELAYS.capture)
      if (fail()) throw new ServiceError('capture_timeout')
      const p = makePair(captured + 1)
      captured += 1
      last = p.capturedAt
      return p
    },
    async stats() {
      return { captured, savedForExport: captured, last }
    },
  }
}
