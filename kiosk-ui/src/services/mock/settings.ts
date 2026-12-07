import { ServiceError, type EdgeConfig, type EdgeServices, type Theme } from '../types'
import { readRegistration } from './device'
import { DELAYS, DEMO_DEVICE_ID, delay } from './fixtures'
import { oneShot, type Scenario } from './scenario'
import { sessionStore } from './sessions'

// Keep key and 'light' fallback rule in sync with public/theme-boot.js.
const KEY = 'gv.theme'

export function createSettings(sc: Scenario): EdgeServices['settings'] {
  const fail = oneShot(sc, 'save-fail')
  let config: EdgeConfig = { deviceId: DEMO_DEVICE_ID, apiBaseUrl: 'http://localhost:3001', edgeMode: 'production', deviceSecretSet: true }
  return {
    getTheme: () => {
      try {
        return localStorage.getItem(KEY) === 'light' ? 'light' : 'dark'
      } catch {
        return 'dark'
      }
    },
    setTheme: (t: Theme) => localStorage.setItem(KEY, t),
    async getConfig() {
      return { ...config, deviceId: readRegistration()?.id ?? DEMO_DEVICE_ID }
    },
    async saveConfig(c) {
      await delay(DELAYS.submitStep)
      if (fail()) throw new ServiceError('save_failed')
      const { deviceSecret, ...rest } = c
      // The secret is never stored or shown: only whether one is set.
      config = { ...config, ...rest, deviceSecretSet: config.deviceSecretSet || !!deviceSecret }
    },
    async localStats() {
      let n = 2
      sessionStore.forEach((s) => (n += s.pairs.length))
      return { pairsOnDisk: n }
    },
  }
}
