import type { EdgeServices } from '../types'
import { readRegistration } from './device'
import { isSessionLocked, sessionStore } from './sessions'

/** Submitted (locked) session pairs are queued, the rest held. The mock never uploads. */
export function createSync(): EdgeServices['sync'] {
  return {
    async status() {
      let held = 0
      let queued = 0
      sessionStore.forEach((s) => (isSessionLocked(s.id) ? (queued += s.pairs.length) : (held += s.pairs.length)))
      return {
        device: readRegistration() ? 'registered' : 'unregistered',
        sync: 'disabled',
        connection: 'unknown',
        counts: { held, queued, acknowledged: 0, quarantinedConflict: 0, failed: 0 },
        lastAcknowledgedAt: null,
        lastError: null,
      }
    },
  }
}
