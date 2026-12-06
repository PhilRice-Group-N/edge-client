import { ServiceError, type EdgeServices, type Session } from '../types'

const pad = (n: number) => String(n).padStart(2, '0')
export function storageLabel(variety: string | null, now = new Date()) {
  const base = (variety?.trim() || 'Session').replace(/\s+/g, '-')
  return `${base}_${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`
}

/** In-memory store shared with the submission mock. */
export const sessionStore = new Map<string, Session>()
let n = 0
let activeId: string | null = null
export const activeSession = () => (activeId ? sessionStore.get(activeId) : undefined)

export function createSessions(): EdgeServices['sessions'] {
  return {
    async create({ operatorName, name, variety }) {
      if (!name.trim()) throw new ServiceError('invalid')
      n += 1
      const s: Session = { id: `s${n}`, operatorName, name: name.trim(), variety: variety?.trim() || null, storageLabel: storageLabel(variety), pairs: [] }
      sessionStore.set(s.id, s)
      activeId = s.id
      return structuredClone(s)
    },
    async deletePair(sessionId, pairId) {
      const s = sessionStore.get(sessionId)
      if (!s) throw new ServiceError('not_found')
      s.pairs = s.pairs.filter((p) => p.id !== pairId).map((p, i) => ({ ...p, index: i + 1 }))
      return structuredClone(s)
    },
    async discard(sessionId) {
      sessionStore.delete(sessionId)
      if (activeId === sessionId) activeId = null
    },
  }
}
