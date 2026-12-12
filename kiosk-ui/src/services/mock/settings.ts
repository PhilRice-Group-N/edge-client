import { ServiceError, type EdgeConfig, type EdgeServices } from '../types'
import { getTheme, setTheme } from '../theme'
import { readRegistration } from './device'
import { DELAYS, DEMO_DEVICE_ID, delay } from './fixtures'
import { oneShot, type Scenario } from './scenario'
import { sessionStore } from './sessions'

export function createSettings(sc: Scenario): EdgeServices['settings'] {
  const fail = oneShot(sc, 'save-fail')
  let config: EdgeConfig = { deviceId: DEMO_DEVICE_ID, apiBaseUrl: 'http://localhost:3001', edgeMode: 'production', deviceSecretSet: true }
  return {
    getTheme,
    setTheme,
    async getConfig() {
      return { ...config, deviceId: readRegistration()?.id ?? DEMO_DEVICE_ID }
    },
    async saveConfig(c) {
      await delay(DELAYS.submitStep)
      if (fail()) throw new ServiceError('save_failed')
      // The device secret is enrolled at the edge console, never through the kiosk (#12).
      config = { ...config, ...c }
    },
    async localStats() {
      let n = 2
      sessionStore.forEach((s) => (n += s.pairs.length))
      return { pairsOnDisk: n }
    },
  }
}
