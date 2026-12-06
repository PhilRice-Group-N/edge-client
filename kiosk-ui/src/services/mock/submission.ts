import { ServiceError, type EdgeServices } from '../types'
import { DELAYS, delay } from './fixtures'
import { oneShot, type Scenario } from './scenario'
import { sessionStore } from './sessions'

export function createSubmission(sc: Scenario): EdgeServices['submission'] {
  const fail = oneShot(sc, 'submit-fail')
  return {
    async submit(sessionId, onStep) {
      onStep('saving')
      await delay(DELAYS.submitStep)
      if (fail()) throw new ServiceError('submit_failed')
      onStep('queued')
      await delay(DELAYS.submitStep)
      return { queuedPairs: sessionStore.get(sessionId)?.pairs.length ?? 0 }
    },
  }
}
