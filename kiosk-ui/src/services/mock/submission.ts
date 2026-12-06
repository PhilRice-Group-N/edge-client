import { ServiceError, type EdgeServices } from '../types'
import { DELAYS, delay } from './fixtures'
import { oneShot, type Scenario } from './scenario'
import { hasInFlightCapture, isSessionLocked, sessionStore, setSessionLocked } from './sessions'

export function createSubmission(sc: Scenario): EdgeServices['submission'] {
  const fail = oneShot(sc, 'submit-fail')
  return {
    async submit(sessionId, onStep) {
      const session = sessionStore.get(sessionId)
      if (!session || session.pairs.length === 0 || hasInFlightCapture(sessionId) || isSessionLocked(sessionId)) {
        throw new ServiceError('invalid')
      }
      const queuedPairs = session.pairs.length
      setSessionLocked(sessionId, true)
      try {
        onStep('saving')
        await delay(DELAYS.submitStep)
        if (fail()) throw new ServiceError('submit_failed')
        onStep('queued')
        await delay(DELAYS.submitStep)
        return { queuedPairs }
      } catch (e) {
        setSessionLocked(sessionId, false)
        throw e
      }
    },
  }
}
