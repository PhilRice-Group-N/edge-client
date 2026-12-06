import { ServiceError, type EdgeServices, type Session } from '../types'
import { oneShot, type Scenario } from './scenario'

const pad = (n: number) => String(n).padStart(2, '0')
export function storageLabel(variety: string | null, now = new Date()) {
  const base = (variety?.trim() || 'Session').replace(/\s+/g, '-')
  return `${base}_${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`
}

/** In-memory store shared with the submission mock. */
export const sessionStore = new Map<string, Session>()
const inFlightCaptures = new Map<string, number>()
const lockedSessions = new Set<string>()
let n = 0
let activeId: string | null = null
export const activeSession = () => (activeId ? sessionStore.get(activeId) : undefined)

export const beginSessionCapture = (sessionId: string | undefined) => {
  if (!sessionId) return () => {}
  inFlightCaptures.set(sessionId, (inFlightCaptures.get(sessionId) ?? 0) + 1)
  let done = false
  return () => {
    if (done) return
    done = true
    const next = (inFlightCaptures.get(sessionId) ?? 1) - 1
    if (next <= 0) inFlightCaptures.delete(sessionId)
    else inFlightCaptures.set(sessionId, next)
  }
}
export const hasInFlightCapture = (sessionId: string) => (inFlightCaptures.get(sessionId) ?? 0) > 0
export const isSessionLocked = (sessionId: string) => lockedSessions.has(sessionId)
export const setSessionLocked = (sessionId: string, locked: boolean) => {
  if (locked) lockedSessions.add(sessionId)
  else lockedSessions.delete(sessionId)
}

export function createSessions(sc: Scenario): EdgeServices['sessions'] {
  const startFail = oneShot(sc, 'session-start-fail')
  const deleteFail = oneShot(sc, 'delete-fail')
  return {
    async create({ operatorName, name, variety }) {
      if (!name.trim()) throw new ServiceError('invalid')
      if (startFail()) throw new ServiceError('unreachable')
      n += 1
      const s: Session = { id: `s${n}`, operatorName, name: name.trim(), variety: variety?.trim() || null, storageLabel: storageLabel(variety), pairs: [] }
      sessionStore.set(s.id, s)
      activeId = s.id
      return structuredClone(s)
    },
    async deletePair(sessionId, pairId) {
      const s = sessionStore.get(sessionId)
      if (!s) throw new ServiceError('not_found')
      if (hasInFlightCapture(sessionId) || isSessionLocked(sessionId)) throw new ServiceError('invalid')
      if (deleteFail()) throw new ServiceError('unreachable')
      s.pairs = s.pairs.filter((p) => p.id !== pairId).map((p, i) => ({ ...p, index: i + 1 }))
      return structuredClone(s)
    },
    async discard(sessionId) {
      sessionStore.delete(sessionId)
      inFlightCaptures.delete(sessionId)
      lockedSessions.delete(sessionId)
      if (activeId === sessionId) activeId = null
    },
  }
}
