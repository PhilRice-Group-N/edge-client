import { isUuid } from '@/lib'
import { ServiceError, type Device, type EdgeServices } from '../types'
import { DELAYS, DEMO_DEVICE_ID, DEMO_DEVICE_NAME, REGIONS, delay } from './fixtures'
import { oneShot, type Scenario } from './scenario'

const KEY = 'gv.device'

const clearStoredRegistration = () => {
  try {
    localStorage.removeItem(KEY)
  } catch {
    // Storage may be unavailable.
  }
}

const isNonEmptyString = (v: unknown): v is string => typeof v === 'string' && v.trim().length > 0

const isValidDevice = (v: unknown): v is Device => {
  if (!v || typeof v !== 'object') return false
  const d = v as Record<string, unknown>
  return isNonEmptyString(d.id) && isNonEmptyString(d.name) && isNonEmptyString(d.regionId) && (d.mode === 'production' || d.mode === 'training')
}

export function readRegistration(): Device | null {
  let raw: string | null
  try {
    raw = localStorage.getItem(KEY)
  } catch {
    return null
  }
  if (raw === null) return null
  try {
    const parsed: unknown = JSON.parse(raw)
    if (isValidDevice(parsed)) return parsed
  } catch {
    // Malformed JSON falls through to clearStoredRegistration().
  }
  clearStoredRegistration()
  return null
}

export function createDevice(sc: Scenario): EdgeServices['device'] {
  const regionsOffline = oneShot(sc, 'regions-offline')
  const offline = oneShot(sc, 'register-offline')
  const claimOffline = oneShot(sc, 'register-offline')
  const slow = oneShot(sc, 'regions-loading-slow')
  const save = (d: Device) => {
    localStorage.setItem(KEY, JSON.stringify(d))
    return d
  }
  if (sc.fresh) clearStoredRegistration()
  return {
    async getRegistration() {
      return readRegistration()
    },
    async listRegions() {
      await delay(slow() ? DELAYS.regions * 5 : DELAYS.regions)
      if (regionsOffline()) throw new ServiceError('unreachable')
      return REGIONS
    },
    async register(regionId) {
      await delay(DELAYS.register)
      if (offline()) throw new ServiceError('unreachable')
      return save({ id: DEMO_DEVICE_ID, name: DEMO_DEVICE_NAME, regionId, mode: 'production' })
    },
    async claim(deviceId) {
      await delay(DELAYS.register)
      if (!isUuid(deviceId)) throw new ServiceError('invalid')
      if (claimOffline()) throw new ServiceError('unreachable')
      if (sc.flags.has('claim-not-found')) throw new ServiceError('not_found')
      return save({ id: deviceId.trim().toLowerCase(), name: DEMO_DEVICE_NAME, regionId: REGIONS[2].id, mode: 'production' })
    },
    async reset() {
      localStorage.removeItem(KEY)
    },
  }
}
