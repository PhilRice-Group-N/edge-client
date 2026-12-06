import { isUuid } from '@/lib'
import { ServiceError, type Device, type EdgeServices } from '../types'
import { DELAYS, DEMO_DEVICE_ID, DEMO_DEVICE_NAME, REGIONS, delay } from './fixtures'
import { oneShot, type Scenario } from './scenario'

const KEY = 'gv.device'

export function readRegistration(): Device | null {
  const raw = localStorage.getItem(KEY)
  return raw ? (JSON.parse(raw) as Device) : null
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
  if (sc.fresh) localStorage.removeItem(KEY)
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
